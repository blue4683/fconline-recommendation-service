"""합성 자료 시연용 Agent 실행기(127.0.0.1:8001 기본).

합성 모드에서만 시작 시각을 합성 자료의 관측 시각으로 넣는다. 관측 자료의 시각·기한은
바꾸지 않으므로 관측 모드가 설정돼 있으면 실행하지 않는다. 모델·DB는 쓰지 않는다.
"""

import argparse
import os
from datetime import datetime, timezone

import uvicorn
from dotenv import load_dotenv

from FRS.schema.scope import ROOT

DEMO_RUN_ID = "demo-synthetic"


class DemoRefused(RuntimeError):
    pass


def demo_environment(environ, now):
    """시연에 넣을 설정을 돌려준다. 관측 모드 설정이 있으면 거부한다."""
    mode = environ.get("AGENT_DATA_MODE", "")
    source = environ.get("AGENT_MATERIAL_SOURCE", "")
    if mode not in ("", "synthetic") or source not in ("", "file"):
        raise DemoRefused(
            "관측 모드가 설정돼 있어 합성 시연을 실행하지 않습니다. "
            "AGENT_DATA_MODE·AGENT_MATERIAL_SOURCE를 비우고 다시 실행하세요."
        )
    return {
        "AGENT_DATA_MODE": "synthetic",
        "AGENT_MATERIAL_SOURCE": "file",
        "AGENT_RUN_ID": DEMO_RUN_ID,
        "AGENT_OBSERVED_AT": now.isoformat(),
        "AGENT_SELECTOR": "rule",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="합성 자료 Agent 시연 서버")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args(argv)
    # 앱과 같은 .env를 먼저 읽어 그 안의 관측 모드 설정도 거부한다.
    load_dotenv(ROOT / ".env", override=False)
    try:
        settings = demo_environment(os.environ, datetime.now(timezone.utc))
    except DemoRefused as exc:
        parser.exit(2, f"{exc}\n")
    os.environ.update(settings)
    print(f"합성 시연 자료의 관측 시각: {settings['AGENT_OBSERVED_AT']}", flush=True)
    uvicorn.run("FRS.api.agent_app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
