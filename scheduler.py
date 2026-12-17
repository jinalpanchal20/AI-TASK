"""Stand-alone scheduler. Use it on a server with RUN_SCHEDULER_IN_APP=false: python scheduler.py"""
from apscheduler.schedulers.blocking import BlockingScheduler

from core.config import settings, setup_logging
from data.seed import bootstrap
from services.jobs import register

if __name__ == "__main__":
    setup_logging()
    bootstrap()
    blocking = BlockingScheduler(timezone=settings.timezone)
    register(blocking)
    try:
        blocking.start()
    except (KeyboardInterrupt, SystemExit):
        pass
