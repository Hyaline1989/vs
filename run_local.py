"""Локальный сервер без автоматических миграций и фоновых задач."""
import os
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    if not (root / 'requirements.db').is_file():
        raise SystemExit('Нет requirements.db: скопируйте локальную базу перед запуском.')
    os.environ['VECTOR_SKIP_DB_INIT'] = '1'
    os.environ['VECTOR_DISABLE_SCHEDULER'] = '1'
    os.environ['REDIS_URL'] = ''
    os.environ['FLASK_ENV'] = 'production'
    from app import app
    app.run(host='127.0.0.1', port=5001, debug=False, use_reloader=False)


if __name__ == '__main__':
    main()
