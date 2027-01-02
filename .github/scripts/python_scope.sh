#!/usr/bin/env bash
# 바뀐 파일로 Python 검증 범위를 정한다. 판단할 수 없으면 전체를 실행한다.
# 사용: python_scope.sh <base> <head>
set -u
if ! files=$(git -c core.quotePath=false diff --name-only "$1" "$2"); then
  printf 'python=true\nfull=true\n'
  exit 0
fi
python=false
full=false
while IFS= read -r file; do
  case "$file" in
    "") ;;
    # 코드와 테스트가 읽는 문서
    docs/examples/* | docs/knowledge/*) python=true ;;
    # 실행 환경이 바뀌거나, 전체 묶음에서만 검증하는 도구
    .github/workflows/ci.yml | .github/scripts/* | requirements* | pyproject.toml | \
      .python-version | tests/conftest.py | docs/stage-w6-evaluation-cases.md | \
      FRS/evaluation/* | FRS/core/position_recommend/* | \
      FRS/core/squad_recommend/benchmark.py | FRS/utils/crawling/*pilot.py)
      python=true
      full=true
      ;;
    docs/* | frontend/* | *.md) ;;
    *) python=true ;;
  esac
done <<<"$files"
printf 'python=%s\nfull=%s\n' "$python" "$full"
