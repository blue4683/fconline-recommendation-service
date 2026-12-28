# F1. 스쿼드 선호 평가 도구

[설계도](../improvement-blueprint.md) §8의 F1 결과다. 합성 자료로만 구현·검증했다. 실제 평가(F2), 사람 판단 수집, 관측 자료 실행은 하지 않았다. `stat_score`는 웹·API에 연결하지 않았고 새 추천 방식도 추가하지 않았다.

## 구성

- `FRS/evaluation/squad_preference.py`: 추출·양식 생성·가져오기·집계
- `FRS/evaluation/squad_preference_form.html`: 블라인드 판단 양식
- `tests/test_squad_preference.py`: 합성 처음부터 끝까지 검증

조건(포메이션·클럽·예산·급여 상한·허용 강화)마다 같은 자료와 같은 질의로 OVR과 비교 방식(`gk_priority_multi_factor`, `stat_score`)을 기존 엔진의 기본 설정으로 푼다. 비교는 항상 OVR 대 비교 방식이다. 좌우와 제시 순서는 명시 시드로 섞는다.

## 실행

```sh
python -m FRS.evaluation.squad_preference prepare --material-dir <가공 JSONL 폴더> --spec <spec.json> --policy <정책.json> --output-dir artifacts/<새 폴더>
python -m FRS.evaluation.squad_preference aggregate --set artifacts/<폴더>/squad-set.json --judgments <judge1.json> <judge2.json> --output artifacts/<폴더>/report.json
```

판단자에게는 `form.html`만 준다. `squad-set.json`에는 방식 대응표가 있다. 합성이 아닌 자료는 `report.json`의 실행 ID·해시가 맞아야 읽는다.

## IMP-10 고정 규칙 (평가 전)

코드의 `DECISION_RULE`이 기준이며 세트에 해시를 기록한다. 해시가 다르면 집계를 거부한다.

| 항목 | 값 |
|---|---|
| 평가자 | 본인 포함 3명 이상, FC온라인을 실제로 하는 사람 |
| 카드 비교 | 보류 표본 80쌍 이상(포지션 묶음 8개 × 10쌍) |
| 스쿼드 비교 | 조건 20개 × 방식 쌍 |
| 선호 비율 | 비교 방식 선택 ÷ (비교 방식 + OVR 선택), 전체 평가자 합산 |
| 구간 | Wilson 95% |
| 채택 | 구간 하한이 50% 초과인 방식만 기본 방식 후보. 아니면 OVR 유지 |
| 부족 | 평가자·조건 수 미달 또는 미응답이 있으면 `insufficient` |
| 별도 보고 | 동등, 판단 불가, 미응답, 동일 스쿼드, 실패, 평가자별 결과 |

**F2 전에 확인할 해석:** 설계도는 분모를 정하지 않았다. 동등·판단 불가·동일 스쿼드·실패를 분모에서 빼는 것은 이번 구현의 선택이다. 바꾸려면 평가 전에 규칙 버전을 올려야 한다.

판정은 관측 자료와 사람 판단일 때만 낸다. 합성 자료나 합성 판단은 `not_evaluated`다.

## 남은 제한

- 여러 평가자가 같은 쌍을 보므로 합산 구간은 독립 표본 가정보다 좁게 나올 수 있다.
- 비교 방식이 둘이면 OVR 스쿼드가 두 번 나오므로 판단자가 반복을 알아챌 수 있다. 필드 밖 배치(등록 포지션 표시)도 방식의 단서가 될 수 있다.
- 조건의 예산·포메이션·클럽 배분은 명세 작성자가 정한다. 도구가 고르게 섞였는지 검사하지 않는다.
- 판단자 자격(실제 플레이 여부)은 도구가 확인하지 않는다.
- 두 방식이 모두 통과할 때 둘 중 고르는 규칙은 없다.
- 카드 80쌍 비교의 구간 계산은 기존 MF-2 평가기에 연결하지 않았다. 표본 수만 규칙에 고정했다.
- 양식의 브라우저 동작(저장·복원)은 실제 브라우저에서 확인하지 않았다.
