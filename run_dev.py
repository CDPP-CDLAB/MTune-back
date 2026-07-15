"""로컬 개발 실행기.

Windows에서 uvicorn은 기본으로 ProactorEventLoop를 쓰는데, psycopg async가 이 루프에서
동작하지 않는다. 이 스크립트는 Selector 루프를 강제한 뒤 서버를 띄운다.
(운영은 Docker(Linux)에서 `uvicorn app.main:app`을 그대로 쓰므로 이 파일이 필요 없다.)

    python run_dev.py
"""
import asyncio
import sys

import uvicorn

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        loop="asyncio",   # uvloop 대신 표준 asyncio → 위 정책이 유지된다
        reload=False,
    )
