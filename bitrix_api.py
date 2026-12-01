# bitrix_api.py - полная версия с получением данных из сделки и отчётами по 1 смене
# -*- coding: utf-8 -*-
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
import re
import base64
from datetime import datetime
from config import *
import logging
from time import monotonic
from normalizer import ObjectNameNormalizer

logger = logging.getLogger(__name__)


def get_agent_name_variants(agent_fullname):
    parts = [part for part in (agent_fullname or '').split() if part]
    variants = []

    def add_variant(value):
        value = ' '.join(value.split())
        if value and value not in variants:
            variants.append(value)

    add_variant(agent_fullname or '')

    if len(parts) >= 2:
        # Supports both "Last First Patronymic" and "First Last Patronymic".
        add_variant(' '.join([parts[1], parts[0], *parts[2:]]))
        add_variant(' '.join([parts[1], parts[0]]))
        add_variant(' '.join(parts[:2]))

    return variants

# Константа для поля "Скан паспорта"
PASSPORT_FIELD = "UF_CRM_1707988048727"
# Константа для поля "ФИО агента"
AGENT_NAME_FIELD = "UF_CRM_1708339537928"
# Константа для поля "Объект от агента"
AGENT_OBJECT_FIELD = "UF_CRM_1777895760218"
# Константа для поля "Email агента"
AGENT_EMAIL_FIELD = "UF_CRM_1778049472057"

# Константы для полей статусов вахтовиков (в СДЕЛКЕ)
CHECK_IN_FIELD = "UF_CRM_1684488791039"      # Дата заселения
SHIFT_1_FIELD = "UF_CRM_1685531338652"      # Дата отработал 1 смену
SHIFT_5_FIELD = "UF_CRM_1684488917199"      # Дата адаптирован (5 смен)


class BitrixAPI:
    def __init__(self, webhook_url):
        self.webhook_url = webhook_url
        self.normalizer = ObjectNameNormalizer()
    
    def get_directed_deals_by_date(self, target_date):
        if isinstance(target_date, str):
            date_str = target_date
        else:
            date_str = target_date.strftime('%Y-%m-%d')
        
        all_deals = self._get_all_deals_raw({
            FIELD_DATE_DIRECTED: date_str
        })
        
        filtered_deals = []
        for deal in all_deals:
            source_id = deal.get('SOURCE_ID')
            if source_id not in EXCLUDED_SOURCES:
                filtered_deals.append(deal)
        
        return self._process_deals_data(filtered_deals)
    
    def get_deals_by_office(self, target_date, office_source=None):
        if isinstance(target_date, str):
            date_str = target_date
        else:
            date_str = target_date.strftime('%Y-%m-%d')
        
        filter_params = {FIELD_DATE_DIRECTED: date_str}
        if office_source:
            filter_params['SOURCE_ID'] = office_source
        
        all_deals = self._get_all_deals_raw(filter_params)
        
        if office_source:
            return self._process_deals_data(all_deals)
        
        filtered_deals = []
        for deal in all_deals:
            source_id = deal.get('SOURCE_ID')
            if source_id not in EXCLUDED_SOURCES:
                filtered_deals.append(deal)
        
        return self._process_deals_data(filtered_deals)
    
    def get_all_offices_stats(self, target_date):
        if isinstance(target_date, str):
            date_str = target_date
        else:
            date_str = target_date.strftime('%Y-%m-%d')
        # Дневные снимки должны использовать ту же классификацию, что и
        # текущий дашборд: после объединения CRM одного SOURCE_ID недостаточно.
        facts = self.get_report_facts_range(date_str, date_str).get(date_str, {})
        result = {
            office: {'count': 0, 'objects': {}}
            for office in ('agent', 'potok', 'gorkiy52', 'bishkek', 'complect')
        }
        office_mapping = {
            'agent': 'agent',
            'potok': 'potok',
            'gorkiy': 'gorkiy52',
            'bishkek': 'bishkek',
            'complect': 'complect',
        }
        for object_name, office_counts in facts.items():
            for report_key, office_name in office_mapping.items():
                count = office_counts.get(report_key, 0)
                if count:
                    result[office_name]['objects'][object_name] = count
                    result[office_name]['count'] += count
        return result
    
    def get_report_facts_range(self, start_date, end_date, include_staff=False):
        """
        Получает факт направлений за период одним проходом по Bitrix.

        Возвращает структуру для отчёта:
        {
            'YYYY-MM-DD': {
                'Название объекта': {
                    'complect': 0,
                    'potok': 0,
                    'gorkiy': 0,
                    'agent': 0,
                    'bishkek': 0
                }
            }
        }
        """
        start_date_str = self._format_date_param(start_date)
        end_date_str = self._format_date_param(end_date)

        logger.info(
            "Получение факта для отчёта одним запросом за период %s - %s",
            start_date_str,
            end_date_str
        )

        deals = self._get_all_deals_raw({
            f'>={FIELD_DATE_DIRECTED}': start_date_str,
            f'<={FIELD_DATE_DIRECTED}': end_date_str
        })

        if not deals:
            return {'facts': {}, 'staff': {}} if include_staff else {}

        filtered_deals = [
            deal for deal in deals
            if deal.get('SOURCE_ID') not in EXCLUDED_SOURCES
        ]

        company_ids = []
        for deal in filtered_deals:
            company_id = deal.get(FIELD_COMPANY)
            if company_id and company_id not in company_ids:
                company_ids.append(company_id)

        companies_info = self._get_companies_info(company_ids)
        facts_by_date = {}
        staff_by_date = {}
        service_by_date = {}

        for deal in filtered_deals:
            date_key = self._extract_date_key(deal.get(FIELD_DATE_DIRECTED))
            if not date_key:
                continue

            company_id = deal.get(FIELD_COMPANY)
            if not company_id:
                continue

            object_name = companies_info.get(company_id, 'Неизвестная компания')
            object_name = self._remove_emoji_only(object_name)
            if not object_name:
                object_name = 'Неизвестная компания'

            staff_name = (deal.get(FIELD_CC_OPERATOR_REPORT) or '').strip()
            office_key = self._get_report_office_key(deal.get('SOURCE_ID'), staff_name)

            if date_key not in facts_by_date:
                facts_by_date[date_key] = {}

            if object_name not in facts_by_date[date_key]:
                facts_by_date[date_key][object_name] = {
                    'complect': 0,
                    'potok': 0,
                    'gorkiy': 0,
                    'agent': 0,
                    'bishkek': 0
                }

            facts_by_date[date_key][object_name][office_key] += 1

            if staff_name.casefold().startswith('сервис'):
                service_counts = service_by_date.setdefault(date_key, {}).setdefault(object_name, {})
                service_counts[office_key] = service_counts.get(office_key, 0) + 1
            if staff_name and not is_operator(staff_name):
                staff_by_date.setdefault(date_key, {})
                staff_by_date[date_key].setdefault(object_name, {})
                staff_by_date[date_key][object_name][staff_name] = (
                    staff_by_date[date_key][object_name].get(staff_name, 0) + 1
                )

        logger.info(
            "Факт для отчёта сгруппирован: %s дат, %s сделок",
            len(facts_by_date),
            len(filtered_deals)
        )
        if include_staff:
            return {
                'facts': facts_by_date,
                'staff': staff_by_date,
                'service': service_by_date
            }
        return facts_by_date

    def _format_date_param(self, value):
        """Возвращает дату в формате YYYY-MM-DD для фильтров Bitrix."""
        if isinstance(value, datetime):
            return value.strftime('%Y-%m-%d')
        return str(value)[:10]

    def _extract_date_key(self, value):
        """Извлекает YYYY-MM-DD из значения даты Bitrix."""
        if not value:
            return ''
        value_str = str(value)
        if len(value_str) >= 10:
            return value_str[:10]
        return value_str

    def _get_report_office_key(self, source_id, staff_name=''):
        """Преобразует SOURCE_ID Bitrix в ключ офиса отчёта."""
        if source_id == SOURCE_AGENT:
            return 'agent'
        if source_id == SOURCE_BISHKEK:
            return 'bishkek'
        # После объединения CRM у сотрудников Потока бывает общий SOURCE_ID
        # Комплекта; в этом случае ориентируемся на префикс сотрудника.
        if staff_name.casefold().startswith('поток'):
            return 'potok'
        if source_id == SOURCE_POTOK:
            return 'potok'
        if source_id == SOURCE_GORKIY52:
            return 'gorkiy'
        return 'complect'
    
    def _get_all_deals_raw(self, filter_params):
        all_deals = []
        start = 0
        limit = 50
        
        while True:
            method = 'crm.deal.list'
            params = {
                'filter': filter_params,
                'select': [
                    'ID', 'TITLE', FIELD_DATE_DIRECTED, FIELD_COMPANY,
                    'SOURCE_ID', FIELD_CC_OPERATOR_REPORT
                ],
                'start': start
            }
            
            try:
                response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=30)
                result = response.json()
                
                if 'result' in result and result['result']:
                    deals_batch = result['result']
                    all_deals.extend(deals_batch)

                    # Bitrix явно сообщает следующую страницу в поле next.
                    # Размер страницы сам по себе не означает, что продолжение есть:
                    # при ровно 50 сделках повторный запрос мог вернуть ту же страницу.
                    next_start = result.get('next')
                    if next_start is None:
                        break

                    if next_start == start:
                        logger.error("Bitrix вернул тот же указатель страницы; загрузка остановлена")
                        break

                    start = next_start
                else:
                    break
                    
            except Exception as e:
                logger.error(f"Ошибка при запросе к Bitrix24: {e}")
                break
        
        logger.info(f"Получено {len(all_deals)} сделок из Bitrix24")
        return all_deals
    
    def _process_deals_data(self, deals):
        if not deals:
            return {}
        
        company_ids = []
        for deal in deals:
            company_id = deal.get(FIELD_COMPANY)
            if company_id and company_id not in company_ids:
                company_ids.append(company_id)
        
        companies_info = self._get_companies_info(company_ids)
        
        grouped_data = {}
        for deal in deals:
            company_id = deal.get(FIELD_COMPANY)
            if company_id:
                company_name = companies_info.get(company_id, 'Неизвестная компания')
                company_name = self._remove_emoji_only(company_name)
                if company_name not in grouped_data:
                    grouped_data[company_name] = 0
                grouped_data[company_name] += 1
        
        return grouped_data
    
    def _remove_emoji_only(self, text):
        """Удаляет только эмодзи, сохраняя оригинальный регистр"""
        if not text:
            return text
        emoji_pattern = re.compile("[" 
            u"\U0001F600-\U0001F64F" 
            u"\U0001F300-\U0001F5FF" 
            u"\U0001F680-\U0001F6FF" 
            u"\U0001F1E0-\U0001F1FF" 
            u"\U00002702-\U000027B0" 
            u"\U000024C2-\U0001F251" 
            u"\U0001F900-\U0001F9FF" 
            u"\U0001FA70-\U0001FAFF" 
            u"\U00002600-\U000027BF" 
            u"\U0001F004-\U0001F0CF" 
            u"\U0001F18E-\U0001F1FF" 
            "]+", flags=re.UNICODE)
        result = emoji_pattern.sub('', text).strip()
        result = ' '.join(result.split())
        return result
    
    def _get_companies_info(self, company_ids):
        if not company_ids:
            return {}
        
        companies_info = {}

        # crm.company.list принимает массив ID и возвращает названия компаний
        # одним лёгким запросом вместо выполнения множества crm.company.get.
        unique_ids = list(dict.fromkeys(str(company_id) for company_id in company_ids))
        batch_size = 50

        for offset in range(0, len(unique_ids), batch_size):
            batch_ids = unique_ids[offset:offset + batch_size]
            try:
                response = requests.post(
                    f"{self.webhook_url}crm.company.list",
                    json={
                        'filter': {'ID': batch_ids},
                        'select': ['ID', 'TITLE']
                    },
                    timeout=15
                )
                response.raise_for_status()
                companies = response.json().get('result', [])

                for company in companies:
                    company_id = str(company.get('ID', ''))
                    if company_id:
                        companies_info[company_id] = company.get('TITLE', 'Неизвестная компания')

                for company_id in batch_ids:
                    companies_info.setdefault(company_id, 'Неизвестная компания')
            except Exception as e:
                logger.error(f"Ошибка загрузки списка компаний: {e}")
                for company_id in batch_ids:
                    companies_info[company_id] = 'Ошибка загрузки'
        
        return companies_info
    
    # ========== МЕТОДЫ ДЛЯ НАПРАВЛЕНИЯ СОТРУДНИКА (ЛИДЫ) ==========
    
    def create_lead_from_direction(self, lead_data):
        """Создаёт лид для направления сотрудника"""
        method = 'crm.lead.add'
        
        title = lead_data.get('title', 'Новое направление')
        agent_object = lead_data.get('agent_object', '')
        agent_email = lead_data.get('agent_email', '')
        
        first_name = lead_data.get('first_name', '')
        last_name = lead_data.get('last_name', '')
        patronymic = lead_data.get('patronymic', '')
        
        full_name = ' '.join([p for p in [last_name, first_name, patronymic] if p])
        
        comments = f"""📋 ИНФОРМАЦИЯ О НАПРАВЛЕНИИ
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

👤 Кандидат: {full_name if full_name else 'Не указан'}
📞 Телефон: {lead_data.get('candidate_phone', 'Не указан')}
🏢 Объект: {agent_object}
💼 Должность: {lead_data.get('position_name', 'Не указана')}
👨‍💼 Направил: {lead_data.get('directed_by', 'Неизвестно')}

📧 Email агента: {agent_email if agent_email else 'Не указан'}

📝 КОММЕНТАРИЙ:
{lead_data.get('comment', 'Нет комментария')}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
        
        agent_name = lead_data.get('agent_name', '')
        if not agent_name:
            agent_name = lead_data.get('directed_by', '')
        
        fields = {
            'TITLE': title,
            'NAME': first_name,
            'LAST_NAME': last_name,
            'SECOND_NAME': patronymic,
            'PHONE': [{'VALUE': lead_data.get('candidate_phone', ''), 'VALUE_TYPE': 'WORK'}],
            'COMMENTS': comments,
            'SOURCE_ID': lead_data.get('source_id', 'WEB'),
            'STATUS_ID': 'NEW',
            'CURRENCY_ID': 'RUB',
            'OPPORTUNITY': 0,
            AGENT_NAME_FIELD: agent_name,
            AGENT_OBJECT_FIELD: agent_object,
        }
        
        if agent_email:
            fields[AGENT_EMAIL_FIELD] = agent_email
        
        params = {'fields': fields}
        
        try:
            logger.info(f"Создание лида: {title}")
            response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=30)
            result = response.json()
            
            if 'result' in result:
                lead_id = result['result']
                logger.info(f"✅ Создан лид ID: {lead_id}")
                return lead_id
            else:
                logger.error(f"Ошибка создания лида: {result}")
                return None
        except Exception as e:
            logger.error(f"Ошибка при создании лида: {e}")
            return None
    
    def upload_files_to_lead_field(self, lead_id, files, field_name):
        """Загружает несколько файлов в пользовательское поле лида через base64"""
        if not files:
            return True
        
        try:
            file_data_array = []
            
            for file in files:
                if not file or not file.filename:
                    continue
                
                file.seek(0)
                file_content = file.read()
                file_base64 = base64.b64encode(file_content).decode('utf-8')
                
                file_data_array.append({
                    'fileData': [file.filename, file_base64]
                })
            
            if not file_data_array:
                return False
            
            method = 'crm.lead.update'
            params = {
                'id': lead_id,
                'fields': {
                    field_name: file_data_array
                }
            }
            
            logger.info(f"Загрузка {len(file_data_array)} файлов в поле {field_name} лида {lead_id}")
            
            response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=120)
            result = response.json()
            
            if 'result' in result:
                logger.info(f"✅ {len(file_data_array)} файлов прикреплены к полю {field_name} лида {lead_id}")
                return True
            else:
                logger.error(f"Ошибка прикрепления файлов: {result}")
                return False
                
        except Exception as e:
            logger.error(f"Ошибка загрузки файлов в поле лида: {e}")
            return False
    
    def create_lead_with_files(self, lead_data, files=None):
        """Создаёт лид и прикрепляет все файлы"""
        lead_id = self.create_lead_from_direction(lead_data)
        
        if not lead_id:
            return None
        
        valid_files = [f for f in files if f and f.filename] if files else []
        
        if valid_files:
            success = self.upload_files_to_lead_field(lead_id, valid_files, PASSPORT_FIELD)
            if success:
                logger.info(f"✅ {len(valid_files)} файлов прикреплены к лиду {lead_id}")
            else:
                logger.warning(f"Не удалось прикрепить файлы к лиду {lead_id}")
        
        return lead_id
    
    def get_source_id_for_direction(self):
        return SOURCE_AGENT
    
    # ========== МЕТОДЫ ДЛЯ СТАТУСОВ ВАХТОВИКОВ (из СДЕЛКИ) ==========
    
    def _get_deal_by_lead_id(self, lead_id):
        """Находит сделку, связанную с лидом"""
        method = 'crm.deal.list'
        params = {
            'filter': {'LEAD_ID': lead_id},
            'select': ['ID', 'LEAD_ID', 'TITLE']
        }
        
        try:
            response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=30)
            result = response.json()
            
            if 'result' in result and result['result']:
                deals = result['result']
                if deals:
                    return deals[0]['ID']
            return None
        except Exception as e:
            logger.error(f"Ошибка поиска сделки по лиду {lead_id}: {e}")
            return None
    
    def _get_deal_statuses(self, deal_id):
        """Получает статусные поля из сделки"""
        method = 'crm.deal.get'
        params = {'id': deal_id}
        
        try:
            response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=30)
            result = response.json()
            
            if 'result' in result:
                deal = result['result']
                
                check_in = deal.get(CHECK_IN_FIELD, '')
                shift_1 = deal.get(SHIFT_1_FIELD, '')
                shift_5 = deal.get(SHIFT_5_FIELD, '')
                
                # Очищаем даты
                for val in [check_in, shift_1, shift_5]:
                    if val and len(str(val)) > 10:
                        if val == check_in:
                            check_in = str(check_in)[:10]
                        elif val == shift_1:
                            shift_1 = str(shift_1)[:10]
                        elif val == shift_5:
                            shift_5 = str(shift_5)[:10]
                
                return {
                    'check_in_date': check_in,
                    'shift_1_date': shift_1,
                    'shift_5_date': shift_5
                }
            return None
        except Exception as e:
            logger.error(f"Ошибка получения статусов из сделки {deal_id}: {e}")
            return None
    
    def get_deals_by_agent_fullname(self, agent_fullname, date_from=None, date_to=None):
        """Получает лиды агента и обогащает их данными из связанных сделок"""
        all_leads = []
        seen_lead_ids = set()

        for agent_name in get_agent_name_variants(agent_fullname):
            filter_params = {
                AGENT_NAME_FIELD: agent_name
            }
            
            if date_from:
                filter_params['>DATE_CREATE'] = date_from + ' 00:00:00'
            if date_to:
                filter_params['<DATE_CREATE'] = date_to + ' 23:59:59'
            
            leads = self._get_all_leads_raw_for_worker(filter_params)
            for lead in leads:
                lead_id = lead.get('ID')
                if lead_id in seen_lead_ids:
                    continue
                seen_lead_ids.add(lead_id)
                all_leads.append(lead)

        return self._process_leads_with_deal_statuses(all_leads)
    
    def _get_all_leads_raw_for_worker(self, filter_params):
        """Получает все лиды с фильтрацией"""
        all_leads = []
        start = 0
        limit = 50
        
        while True:
            method = 'crm.lead.list'
            params = {
                'filter': filter_params,
                'select': [
                    'ID', 'TITLE', 'NAME', 'LAST_NAME', 'SECOND_NAME',
                    'DATE_CREATE',
                    AGENT_NAME_FIELD,
                    AGENT_OBJECT_FIELD,
                ],
                'start': start
            }
            
            try:
                response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=30)
                result = response.json()
                
                if 'result' in result and result['result']:
                    leads_batch = result['result']
                    all_leads.extend(leads_batch)
                    
                    if len(leads_batch) < limit:
                        break
                    
                    start += limit
                else:
                    break
                    
            except Exception as e:
                logger.error(f"Ошибка при запросе лидов к Bitrix24: {e}")
                break
        
        logger.info(f"Получено {len(all_leads)} лидов из Bitrix24 для агента")
        return all_leads
    
    def _process_leads_with_deal_statuses(self, leads):
        """Обрабатывает лиды и получает статусы из связанных сделок"""
        if not leads:
            return []
        
        result = []
        for lead in leads:
            # Собираем ФИО вахтовика
            first_name = lead.get('NAME', '')
            last_name = lead.get('LAST_NAME', '')
            second_name = lead.get('SECOND_NAME', '')
            
            worker_full_name = ' '.join([p for p in [last_name, first_name, second_name] if p]).strip()
            if not worker_full_name:
                worker_full_name = lead.get('TITLE', 'Не указано')
            
            # Ищем связанную сделку
            deal_id = self._get_deal_by_lead_id(lead.get('ID'))
            
            check_in = ''
            shift_1 = ''
            shift_5 = ''
            
            if deal_id:
                logger.info(f"🔍 Найдена сделка {deal_id} для лида {lead.get('ID')}")
                statuses = self._get_deal_statuses(deal_id)
                if statuses:
                    check_in = statuses.get('check_in_date', '')
                    shift_1 = statuses.get('shift_1_date', '')
                    shift_5 = statuses.get('shift_5_date', '')
                    logger.info(f"📋 Из сделки {deal_id}: заселение='{check_in}', 1 смена='{shift_1}', 5 смен='{shift_5}'")
            else:
                logger.warning(f"⚠️ Для лида {lead.get('ID')} не найдена связанная сделка")
            
            # Преобразуем формат DD.MM.YYYY в YYYY-MM-DD если нужно
            for date_val in [check_in, shift_1, shift_5]:
                if date_val and '.' in date_val:
                    try:
                        parts = date_val.split('.')
                        if len(parts) == 3:
                            new_date = f"{parts[2]}-{parts[1]}-{parts[0]}"
                            if date_val == check_in:
                                check_in = new_date
                            elif date_val == shift_1:
                                shift_1 = new_date
                            elif date_val == shift_5:
                                shift_5 = new_date
                    except:
                        pass
            
            logger.info(f"📋 Лид {lead.get('ID')}: заселение='{check_in}', 1 смена='{shift_1}', 5 смен='{shift_5}'")
            
            deal_date = lead.get('DATE_CREATE', '')
            if deal_date and len(str(deal_date)) > 10:
                deal_date = str(deal_date)[:10]
            
            result.append({
                'lead_id': lead.get('ID'),
                'title': lead.get('TITLE'),
                'worker_full_name': worker_full_name,
                'agent_full_name': lead.get(AGENT_NAME_FIELD, ''),
                'object_name': lead.get(AGENT_OBJECT_FIELD, ''),
                'deal_date': deal_date,
                'check_in_date': check_in,
                'shift_1_date': shift_1,
                'shift_5_date': shift_5
            })
        
        return result
    
    def sync_worker_statuses_for_agent(self, agent_fullname, date_from=None, date_to=None):
        from database.worker_status import save_or_update_worker_status
        
        leads = self.get_deals_by_agent_fullname(agent_fullname, date_from, date_to)
        synced_count = 0
        
        for lead in leads:
            save_or_update_worker_status(
                lead_id=lead['lead_id'],
                worker_full_name=lead['worker_full_name'],
                agent_full_name=agent_fullname,
                deal_date=lead['deal_date'],
                check_in_date=lead['check_in_date'],
                shift_1_date=lead['shift_1_date'],
                shift_5_date=lead['shift_5_date']
            )
            synced_count += 1
        
        logger.info(f"Синхронизировано {synced_count} записей для агента {agent_fullname}")
        return synced_count
    
    def get_lead_by_id(self, lead_id):
        """Получает данные лида и статусы из связанной сделки"""
        method = 'crm.lead.get'
        params = {'id': lead_id}
        
        try:
            response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=30)
            result = response.json()
            
            if 'result' in result:
                lead = result['result']
                
                first_name = lead.get('NAME', '')
                last_name = lead.get('LAST_NAME', '')
                second_name = lead.get('SECOND_NAME', '')
                worker_full_name = ' '.join([p for p in [last_name, first_name, second_name] if p]).strip()
                if not worker_full_name:
                    worker_full_name = lead.get('TITLE', 'Не указано')
                
                # Ищем связанную сделку
                deal_id = self._get_deal_by_lead_id(lead_id)
                check_in = ''
                shift_1 = ''
                shift_5 = ''
                
                if deal_id:
                    statuses = self._get_deal_statuses(deal_id)
                    if statuses:
                        check_in = statuses.get('check_in_date', '')
                        shift_1 = statuses.get('shift_1_date', '')
                        shift_5 = statuses.get('shift_5_date', '')
                
                return {
                    'lead_id': lead.get('ID'),
                    'worker_full_name': worker_full_name,
                    'agent_full_name': lead.get(AGENT_NAME_FIELD, ''),
                    'object_name': lead.get(AGENT_OBJECT_FIELD, ''),
                    'check_in_date': check_in,
                    'shift_1_date': shift_1,
                    'shift_5_date': shift_5
                }
            else:
                logger.error(f"Ошибка получения лида {lead_id}: {result}")
                return None
                
        except Exception as e:
            logger.error(f"Ошибка при получении лида {lead_id}: {e}")
            return None
    
    def debug_lead_fields(self, lead_id):
        """Диагностика лида и связанной сделки"""
        method = 'crm.lead.get'
        params = {'id': lead_id}
        
        try:
            response = requests.post(f"{self.webhook_url}{method}", json=params, timeout=30)
            result = response.json()
            
            if 'result' in result:
                lead = result['result']
                logger.info(f"\n{'='*60}")
                logger.info(f"Диагностика лида {lead_id}")
                logger.info(f"{'='*60}")
                
                # Ищем связанную сделку
                deal_id = self._get_deal_by_lead_id(lead_id)
                logger.info(f"Связанная сделка: {deal_id}")
                
                if deal_id:
                    # Получаем статусы из сделки
                    statuses = self._get_deal_statuses(deal_id)
                    if statuses:
                        logger.info(f"Дата заселения (из сделки): {statuses.get('check_in_date')}")
                        logger.info(f"Дата 1 смены (из сделки): {statuses.get('shift_1_date')}")
                        logger.info(f"Дата 5 смен (из сделки): {statuses.get('shift_5_date')}")
                
                logger.info(f"{'='*60}\n")
                return lead
            else:
                logger.error(f"Ошибка получения лида: {result}")
                return None
        except Exception as e:
            logger.error(f"Ошибка: {e}")
            return None


# ========== КЛАСС ДЛЯ ОТЧЁТОВ ПО 1 СМЕНЕ (ИЗ ТЕЛЕГРАМ БОТА) ==========

class ShiftReportAPI:
    """API для отчётов по отработавшим 1 смену"""
    
    def __init__(self, webhook_url=BITRIX_WEBHOOK_URL):
        self.webhook_url = webhook_url
        self._report_deadline = None

    def _report_request(self, session, method, params):
        """Ограничиваем суммарное ожидание и не возвращаем частичный отчёт."""
        if self._report_deadline is None:
            self._report_deadline = monotonic() + 20
        remaining = self._report_deadline - monotonic()
        if remaining < 1:
            raise RuntimeError('Битрикс24 отвечает слишком долго. Попробуйте повторить отчёт позже.')
        try:
            response = session.post(
                f'{self.webhook_url}{method}', json=params,
                timeout=(min(3, remaining / 2), min(8, remaining / 2))
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.exceptions.RequestException, ValueError) as exc:
            logger.warning('Ошибка загрузки отчёта: метод=%s тип=%s', method, type(exc).__name__)
            raise RuntimeError('Не удалось получить данные из Битрикс24. Повторите загрузку отчёта.') from None
        if not isinstance(payload, dict) or payload.get('error') or not isinstance(payload.get('result'), list):
            logger.warning('Некорректный ответ Битрикс24: метод=%s', method)
            raise RuntimeError('Битрикс24 отклонил запрос отчёта. Повторите загрузку позже.')
        return payload['result']

    def get_object_stage_report(self, stage, start_date_str, end_date_str):
        """Направления или заселения по объектам за период события."""
        date_field = {
            'directed': FIELD_DATE_DIRECTED,
            'in_transit': FIELD_DATE_DIRECTED,
            'checked_in': CHECK_IN_FIELD,
        }.get(stage)
        if not date_field:
            raise ValueError('Неизвестный этап отчёта')

        deals = []
        start = 0
        retries = Retry(total=2, connect=2, read=0, status=0,
                        backoff_factor=0.5, allowed_methods={'POST'})
        with requests.Session() as session:
            session.mount('https://', HTTPAdapter(max_retries=retries))
            while True:
                params = {
                    'filter': {
                        f'>={date_field}': start_date_str,
                        f'<={date_field}': end_date_str,
                    },
                    'select': [
                        'ID', 'STAGE_ID', date_field, FIELD_COMPANY, 'SOURCE_ID',
                        FIELD_CC_OPERATOR, FIELD_CC_OPERATOR_REPORT, FIELD_AGENT_FIO,
                    ],
                    'start': start,
                }
                if stage == 'in_transit':
                    params['filter'] = {'STAGE_ID': IN_TRANSIT_STAGE_ID}
                try:
                    response = session.post(
                        f'{self.webhook_url}crm.deal.list', json=params, timeout=(5, 30)
                    )
                    response.raise_for_status()
                except requests.exceptions.RequestException as exc:
                    raise RuntimeError(f'Сбой запроса сделок Битрикс24 ({type(exc).__name__})') from None
                result = response.json()
                if result.get('error'):
                    raise RuntimeError(result.get('error_description') or result['error'])
                deals.extend(result.get('result') or [])
                next_start = result.get('next')
                if next_start is None:
                    break
                if next_start == start:
                    raise RuntimeError('Битрикс вернул повторную страницу сделок')
                start = next_start

        filtered = [deal for deal in deals if deal.get(date_field) and deal.get(date_field) != 'N']
        if stage == 'in_transit':
            filtered = [deal for deal in deals if str(deal.get('STAGE_ID')) == IN_TRANSIT_STAGE_ID]
        return self._group_by_companies(filtered, include_staff=True)

    def get_manager_result_deals(self, start_date_str, end_date_str):
        """Сделки когорты по дате направления с текущими датами последующих этапов."""
        deals = []
        start = 0
        retries = Retry(
            total=2, connect=2, read=0, status=0,
            backoff_factor=0.5, allowed_methods={'POST'}
        )
        with requests.Session() as session:
            session.mount('https://', HTTPAdapter(max_retries=retries))
            while True:
                params = {
                    'filter': {
                        f'>={FIELD_DATE_DIRECTED}': start_date_str,
                        f'<={FIELD_DATE_DIRECTED}': end_date_str
                    },
                    'select': [
                        'ID', 'SOURCE_ID', FIELD_DATE_DIRECTED, FIELD_CC_OPERATOR_REPORT,
                        FIELD_AGENT_FIO, CHECK_IN_FIELD, SHIFT_1_FIELD, SHIFT_5_FIELD
                    ],
                    'start': start
                }
                try:
                    response = session.post(
                        f'{self.webhook_url}crm.deal.list', json=params, timeout=(5, 30)
                    )
                    response.raise_for_status()
                except requests.exceptions.RequestException as exc:
                    raise RuntimeError(f'Сбой запроса сделок Битрикс24 ({type(exc).__name__})') from None
                result = response.json()
                if result.get('error'):
                    raise RuntimeError(result.get('error_description') or result['error'])
                deals.extend(result.get('result') or [])
                next_start = result.get('next')
                if next_start is None:
                    break
                if next_start == start:
                    raise RuntimeError('Битрикс вернул повторную страницу сделок')
                start = next_start
        return deals
    
    def _get_filtered_deals(self, start_date_str, end_date_str, include_all=False):
        """
        Возвращает сделки, прошедшие все фильтры, но без группировки.
        ДОБАВЛЕНА ОТЛАДКА: логирует каждый этап фильтрации.
        """
        deals = self._get_deals_by_date(start_date_str, end_date_str)
        logger.info(f"📊 [1 смена] Всего сделок за период: {len(deals)}")
        
        # Оставляем только с отработанной сменой (заполненное и не 'N')
        worked = [d for d in deals if d.get(FIELD_WORKED_1_SHIFT) and d.get(FIELD_WORKED_1_SHIFT) != 'N']
        logger.info(f"📊 [1 смена] После фильтра 'отработал 1 смену': {len(worked)}")

        if include_all:
            return worked
        
        # Без заполненного ФИО агента
        no_agent = [d for d in worked if not d.get(FIELD_AGENT_FIO)]
        logger.info(f"📊 [1 смена] После фильтра 'без агента': {len(no_agent)}")
        
        # Исключаем операторов и Спутник.
        clean = [
            d for d in no_agent
            if not is_operator(d.get(FIELD_CC_OPERATOR, ''))
            and not is_operator(d.get(FIELD_CC_OPERATOR_REPORT, ''))
            and not (d.get(FIELD_CC_OPERATOR_REPORT, '') or '').strip().casefold().startswith('спутник')
        ]
        logger.info(f"📊 [1 смена] После фильтра 'не оператор и не Спутник': {len(clean)}")
        
        # ДОПОЛНИТЕЛЬНАЯ ОТЛАДКА: показываем первые 5 сделок для проверки
        if clean:
            sample = clean[:5]
            for i, d in enumerate(sample):
                logger.info(f"📊 [1 смена] Пример сделки {i+1}: SOURCE_ID={d.get('SOURCE_ID')}, FIELD_COMPANY={d.get(FIELD_COMPANY)}")
        
        return clean
    
    def _get_deals_by_date(self, start_date_str, end_date_str):
        """Загружает сделки за период только с фильтром по дате направления."""
        all_deals = []
        last_id = 0
        limit = 50
        started = monotonic()
        self._report_deadline = started + 20
        filter_params = {
            f'>={FIELD_DATE_DIRECTED}': start_date_str,
            f'<={FIELD_DATE_DIRECTED}': end_date_str
        }
        with requests.Session() as session:
            while True:
                params = {
                    'filter': {**filter_params, '>ID': last_id},
                    'order': {'ID': 'ASC'},
                    'select': [
                        'ID', 'TITLE',
                        FIELD_DATE_DIRECTED,
                        FIELD_COMPANY,
                        'SOURCE_ID',
                        FIELD_CC_OPERATOR,
                        FIELD_CC_OPERATOR_REPORT,
                        FIELD_WORKED_1_SHIFT,
                        FIELD_AGENT_FIO
                    ],
                    # Не пересчитывать total для каждой страницы; листаем по ID.
                    'start': -1
                }
                batch = self._report_request(session, 'crm.deal.list', params)
                if not batch:
                    break
                ids = [int(deal['ID']) for deal in batch]
                if any(value <= last_id for value in ids) or ids != sorted(set(ids)):
                    raise RuntimeError('Битрикс24 вернул повторную или неверную страницу сделок.')
                last_id = ids[-1]
                all_deals.extend(batch)
                logger.info('[1 смена] Загружено %s сделок за %.2f с', len(all_deals), monotonic() - started)
                if len(batch) < limit:
                    break
        logger.info('Получено %s сделок для отчёта по 1 смене за %.2f с', len(all_deals), monotonic() - started)
        return all_deals
    
    def get_shift_report(self, start_date_str, end_date_str):
        """Отчёт по отработавшим 1 смену с разбивкой по компаниям."""
        deals = self._get_filtered_deals(start_date_str, end_date_str, include_all=True)
        result = self._group_by_companies(deals)
        logger.info(f"📊 [1 смена] Итоговый отчёт по объектам: {sum(sum(v.values()) for v in result.values()) if result else 0} записей")
        return result
    
    def _group_by_companies(self, deals, include_staff=False):
        """Группировка по компаниям (для отчёта по объектам)."""
        report = {'Основной': {}, 'Агенты': {}, 'Опер и Спутник': {}}
        staff_report = {'Основной': {}, 'Агенты': {}, 'Опер и Спутник': {}}
        company_ids = list({d.get(FIELD_COMPANY) for d in deals if d.get(FIELD_COMPANY)})
        companies_info = self._get_companies_info(company_ids)

        for deal in deals:
            company = companies_info.get(deal.get(FIELD_COMPANY))
            if not company:
                continue
            operator_names = [
                (deal.get(field) or '').strip().casefold()
                for field in (FIELD_CC_OPERATOR, FIELD_CC_OPERATOR_REPORT)
            ]
            if deal.get(FIELD_AGENT_FIO) or deal.get('SOURCE_ID') == SOURCE_AGENT:
                category = 'Агенты'
            elif any(name.startswith(('опер', 'спутник')) for name in operator_names):
                category = 'Опер и Спутник'
            else:
                category = 'Основной'
            grouped = report[category]
            grouped[company] = grouped.get(company, 0) + 1
            if include_staff:
                name_fields = (
                    (FIELD_AGENT_FIO, FIELD_CC_OPERATOR_REPORT, FIELD_CC_OPERATOR)
                    if category == 'Агенты'
                    else (FIELD_CC_OPERATOR_REPORT, FIELD_CC_OPERATOR, FIELD_AGENT_FIO)
                )
                staff_name = next(
                    ((deal.get(field) or '').strip() for field in name_fields
                     if (deal.get(field) or '').strip()),
                    'Без сотрудника'
                )
                staff_group = staff_report[category]
                staff_group[staff_name] = staff_group.get(staff_name, 0) + 1
        if include_staff:
            return report, staff_report
        return report
    
    def get_staff_report(self, start_date_str, end_date_str):
        """Отчёт по отработавшим 1 смену с разбивкой по сотрудникам."""
        deals = self._get_filtered_deals(start_date_str, end_date_str)
        result = self._group_by_staff(deals)
        logger.info(f"📊 [1 смена] Итоговый отчёт по сотрудникам: {sum(sum(v.values()) for v in result.values()) if result else 0} записей")
        return result

    def get_payroll_deals(self, start_date_str, end_date_str, department='komplekt'):
        """Отдельные начисления Комплекта и Потока; общие исключения сохраняются."""
        if department not in ('komplekt', 'potok'):
            raise ValueError('Расчёт для этого подразделения пока недоступен')
        deals = self._get_filtered_deals(start_date_str, end_date_str)
        deals = [d for d in deals
                 if d.get('SOURCE_ID') not in (SOURCE_AGENT, SOURCE_BISHKEK)
                 and not (d.get(FIELD_CC_OPERATOR_REPORT) or '').strip().casefold().startswith(('сервис', 'бишкек'))
                 and ((d.get('SOURCE_ID') == SOURCE_POTOK or
                       (d.get(FIELD_CC_OPERATOR_REPORT) or '').strip().casefold().startswith('поток'))
                      == (department == 'potok'))]
        company_ids = list({d.get(FIELD_COMPANY) for d in deals if d.get(FIELD_COMPANY)})
        companies = self._get_companies_info(company_ids)
        result = []
        for deal in deals:
            directed = self._extract_date(deal.get(FIELD_DATE_DIRECTED))
            shifted = self._extract_date(deal.get(FIELD_WORKED_1_SHIFT))
            result.append({
                'deal_id': deal.get('ID'),
                'candidate': deal.get('TITLE') or 'Без имени',
                'staff': (deal.get(FIELD_CC_OPERATOR_REPORT) or '').strip() or 'Без сотрудника',
                'object_name': companies.get(deal.get(FIELD_COMPANY), 'Объект не указан'),
                'directed_date': directed,
                'shift_date': shifted,
            })
        return result

    @staticmethod
    def _extract_date(value):
        if not value or value == 'N':
            return ''
        text = str(value)
        if re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', text[:10]):
            try:
                return datetime.strptime(text[:10], '%d.%m.%Y').strftime('%Y-%m-%d')
            except ValueError:
                return ''
        return text[:10] if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text[:10]) else ''
    
    def _group_by_staff(self, deals):
        """Группировка по полю Сотрудник Колл-центра (ОТЧЕТ)."""
        categories = {
            'Поток': [],
            'Комплект': [],
            'Сервис': [],
            'Бишкек': []
        }
        exclude = {SOURCE_AGENT}
        
        for d in deals:
            src = d.get('SOURCE_ID')
            if src in exclude:
                continue

            staff = (d.get(FIELD_CC_OPERATOR_REPORT) or '').strip()
            if staff.casefold().startswith('сервис'):
                categories['Сервис'].append(d)
            elif src == SOURCE_BISHKEK:
                categories['Бишкек'].append(d)
            elif staff.casefold().startswith('поток') or src == SOURCE_POTOK:
                categories['Поток'].append(d)
            else:
                categories['Комплект'].append(d)
        
        report = {}
        for cat_name, deal_list in categories.items():
            if not deal_list:
                report[cat_name] = {}
                continue
            grouped = {}
            for d in deal_list:
                staff = d.get(FIELD_CC_OPERATOR_REPORT)
                if staff and not is_operator(staff):
                    grouped[staff] = grouped.get(staff, 0) + 1
            report[cat_name] = grouped
        return report
    
    def _get_companies_info(self, company_ids):
        """Получает названия компаний по ID"""
        if not company_ids:
            return {}
        info = {}
        started = monotonic()
        unique_ids = list(dict.fromkeys(str(cid) for cid in company_ids))
        with requests.Session() as session:
            for offset in range(0, len(unique_ids), 50):
                companies = self._report_request(session, 'crm.company.list', {
                    'filter': {'ID': unique_ids[offset:offset + 50]},
                    'select': ['ID', 'TITLE'],
                })
                for company in companies:
                    info[str(company['ID'])] = company.get('TITLE', 'Неизвестная компания')
        # Сохраняем тип ключей исходных сделок (Битрикс может вернуть int или str).
        info = {cid: info[str(cid)] for cid in company_ids if str(cid) in info}
        logger.info('[Отчёт] Названия %s объектов загружены за %.2f с', len(info), monotonic() - started)
        return info
    
    def add_emoji(self, company_name):
        """Добавляет эмодзи к названию компании"""
        for key, emoji in COMPANY_EMOJIS.items():
            if key in company_name:
                return f"{emoji} {company_name}"
        return f"{DEFAULT_EMOJI} {company_name}"
