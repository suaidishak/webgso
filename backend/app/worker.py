"""Worker process: python -m app.worker"""
import asyncio
import logging

from .scheduler import run_forever

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
# httpx logs full request URLs at INFO, which would leak plant API keys sent as query parameters.
logging.getLogger("httpx").setLevel(logging.WARNING)


async def main():
    await run_forever()


if __name__ == "__main__":
    asyncio.run(main())
