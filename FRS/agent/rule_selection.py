"""모델 없이 후보에 코드가 정한 field대로 ID를 돌려준다. I/O와 추측은 없다."""

from FRS.agent.candidates import FIELDS, CandidateSet, canonical


class RuleIDSelector:
    """결과는 모델 응답과 똑같이 decode_selection의 검증을 거친다."""

    def select(self, candidates: CandidateSet) -> str:
        return canonical(
            {
                "candidate_set_id": candidates.candidate_set_id,
                **{
                    field: [
                        value.candidate_id
                        for value in candidates.candidates
                        if value.field == field
                    ]
                    for field in FIELDS
                },
                "unsupported": [],
            }
        ).decode()
