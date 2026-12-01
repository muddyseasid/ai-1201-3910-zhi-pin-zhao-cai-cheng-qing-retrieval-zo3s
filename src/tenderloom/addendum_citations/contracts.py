from dataclasses import dataclass, field
from typing import Mapping

from ..model import ContractError, integer, mapping, number


@dataclass(frozen=True)
class DisplayPolicy:
    floor: float
    request_cap: int
    settings: Mapping = field(default_factory=dict)

    @classmethod
    def load(cls, policy):
        params = mapping(policy.get('selection', {}), 'selection')
        return cls(number(params.get('floor', .08), 'score floor', 0, 20),
                   integer(params.get('request_cap', 15), 'request_cap', 1, 30), params)


def render(candidate):
    return {'key': candidate.key, 'title': candidate.row['title'], 'score': round(candidate.score, 7),
            'revision': candidate.row['revision'], 'group': candidate.row['group'],
            'source': candidate.source, 'evidence': [item for item in candidate.evidence if item['type'] != 'passage']}


def authority_tier(candidate):
    """法理顺位层：在期有效链头补遗高于基础说明等普通条目。

    时效信号（衰减、临期加成）只在同一权威层内参与排序，不得越过补遗链的法理顺位，
    从而避免“临期基础说明挤掉高优补遗 / 衰减补遗被基础说明压过”的排序倒挂。
    """
    for crumb in candidate.evidence:
        if crumb.get('type') == 'operator_check' and crumb.get('disclosure') == 'live_addendum':
            return 1
    return 0


def surviving(pool, policy):
    return [hit for hit in pool if hit.score > 0 and hit.score >= policy.floor]


def canonical_order(pool):
    return sorted(pool, key=lambda hit: (-authority_tier(hit), -hit.score, -hit.row['revision'], hit.key))


def demand_limit(request, policy):
    return min(request.limit, policy.request_cap)


def selection_metrics(pool, items):
    by_key = {item.key: item for item in pool}
    shown = [by_key[item['key']] for item in items]
    count = len(shown)
    groups_available = {hit.row['group'] for hit in pool}
    groups_shown = {hit.row['group'] for hit in shown}
    from math import fsum
    total_score = fsum(item.score for item in shown)
    return {'shown': count, 'eligible': len(pool), 'groups_shown': len(groups_shown),
            'groups_eligible': len(groups_available), 'mean_score': round(total_score/count, 7) if count else None}
