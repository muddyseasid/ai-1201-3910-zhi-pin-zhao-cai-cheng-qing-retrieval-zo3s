"""公告时钟失真与补遗链权威顺位的回归测试。

需求要点：
- 在期有效链头补遗的法理顺位高于一切纯时效信号，临期加成不得挤掉高优补遗。
- 查询固定在同一时刻；未来时刻公告不获临期加成，过期公告不越过在期版本。
- 链头补遗不因基础说明临期而失去唯一可引段落；引文只取同一可见版本。
"""
from dataclasses import replace

from tenderloom.flow import Desk
from tenderloom.model import Request, record
from tenderloom.notice_freshness.contracts import Cohort, SignalPolicy
from tenderloom.notice_freshness.freshness import configure, weight
from tests.fixture import Base


def addendum_doc(key, amendment, observed_at, *, value=0.9, slot_at=None,
                 starts=1000, ends=20000, revision=1, body=None):
    clock = {'observed_at': observed_at, 'value': value}
    if slot_at is not None:
        clock['slot_at'] = slot_at
    return {
        'key': key, 'revision': revision, 'title': '布面色差补遗',
        'body': body or '布面色差补遗。对色样必须在指定光源下与封存色卡逐片比对。',
        'region': 'central', 'group': 'colour', 'roles': [], 'tags': ['布面色差'],
        'facets': {}, 'starts': starts, 'ends': ends,
        'attributes': {'clearance': 'release-main', 'amendment': amendment, 'clock': clock},
    }


def base_doc(key, observed_at, *, value=0.95, slot_at=None, starts=1000, ends=20000, revision=1):
    clock = {'observed_at': observed_at, 'value': value}
    if slot_at is not None:
        clock['slot_at'] = slot_at
    return {
        'key': key, 'revision': revision, 'title': '布面色差基础说明',
        'body': '布面色差基础说明。对色样必须在指定光源下与封存色卡逐片比对。',
        'region': 'central', 'group': 'colour', 'roles': [], 'tags': ['布面色差'],
        'facets': {}, 'starts': starts, 'ends': ends,
        'attributes': {'clearance': 'release-main', 'clock': clock},
    }


POLICY = {
    'selection': {'character_budget': 240, 'per_document': 2},
    'guard': {'lead': 60, 'clearances': {'release-main': {'revision': 1, 'release_at': 0}}},
    'signal': {},
    'operation': {'addenda': [
        {'id': 'high-prec', 'issued': 1500, 'revision': 1, 'precedence': 20},
        {'id': 'low-prec', 'issued': 1600, 'revision': 1, 'precedence': 2},
    ]},
}

# lot=loom-b：两条补遗都适用（photo-light 那种带 lots 限制的场景在 operator_checks 中另测）
QUERY = {'query': '布面色差', 'actor': 'desk', 'at': 12000, 'limit': 10,
         'facets': {'lot': 'loom-b', 'topic': 'colour'}}


class AuthorityOrderingBase(Base):
    def publish(self, records, policy=None):
        desk = Desk(self.home)
        desk.catalog.promote({'expected_epoch': 0, 'operator': 'desk',
                              'records': records, 'policy': policy or POLICY})
        return desk

    def keys(self, desk, query=None):
        return [item['key'] for item in desk.find(query or QUERY)['items']]


class TestAuthorityPrecedence(AuthorityOrderingBase):
    def test_urgent_base_notice_cannot_displace_live_addendum(self):
        # 基础说明：新观测 + slot 临期加成；补遗：旧观测、衰减更重但仍是在期链头。
        desk = self.publish([
            addendum_doc('addendum-doc', 'high-prec', observed_at=2000),
            base_doc('base-doc', observed_at=11900, slot_at=12100),
        ])
        answer = desk.find(QUERY)
        self.assertEqual(self.keys(desk), ['addendum-doc', 'base-doc'])
        addendum, base = answer['items']
        # 纯时效分数基础说明更高，却仍必须排在补遗之后。
        self.assertGreater(base['score'], addendum['score'])
        tier = {item['key']: next(e.get('disclosure') for e in item['evidence']
                                  if e.get('type') == 'operator_check') for item in answer['items']}
        self.assertEqual(tier['addendum-doc'], 'live_addendum')
        self.assertEqual(tier['base-doc'], 'published_base_terms')

    def test_decayed_addendum_still_heads_over_base_notice(self):
        # 补遗信号已显著衰减，但法理顺位仍高于在期基础说明。
        desk = self.publish([
            addendum_doc('aged-addendum', 'high-prec', observed_at=1200, value=0.5),
            base_doc('fresh-base', observed_at=11950, value=0.99, slot_at=12050),
        ])
        self.assertEqual(self.keys(desk), ['aged-addendum', 'fresh-base'])

    def test_addenda_ordered_by_score_inside_authority_tier(self):
        # 两条互不替换、均在期的独立链头补遗：权威层相同，回到相关性×信号的时效排序。
        desk = self.publish([
            addendum_doc('old-addendum', 'low-prec', observed_at=2000,
                         body='布面色差旧补遗。对色样必须在指定光源下与封存色卡逐片比对。'),
            addendum_doc('new-addendum', 'high-prec', observed_at=11900, slot_at=12100,
                         body='布面色差新补遗。对色样必须在指定光源下与封存色卡逐片比对。'),
        ])
        self.assertEqual(self.keys(desk), ['new-addendum', 'old-addendum'])

    def test_replaced_addendum_never_outranks_chain_head(self):
        # low-prec 被 high-prec 替换：引用 low-prec 的文档应被 operator 链拒绝，而非靠时效露出。
        policy = {**POLICY, 'operation': {'addenda': [
            {'id': 'low-prec', 'issued': 1500, 'revision': 1, 'precedence': 2},
            {'id': 'high-prec', 'issued': 1600, 'revision': 1, 'precedence': 20,
             'replaces': ['low-prec']},
        ]}}
        desk = self.publish([
            addendum_doc('stale-link', 'low-prec', observed_at=11990, value=1.0, slot_at=12050),
            addendum_doc('chain-head', 'high-prec', observed_at=2000),
        ], policy=policy)
        answer = desk.find(QUERY)
        self.assertEqual(self.keys(desk), ['chain-head'])
        self.assertEqual(answer['filtered'].get('ADDENDUM_NOT_APPLICABLE'), 1)


class TestClockDistortion(AuthorityOrderingBase):
    def test_future_clock_gets_no_urgency_bonus(self):
        policy = SignalPolicy.parse({})
        limits = configure(policy)
        request = Request.parse(QUERY)
        future = record(addendum_doc('future', 'high-prec', observed_at=15000,
                                     value=1.0, slot_at=15500))
        value, origin = weight(future, request, Cohort(), policy, limits)
        self.assertEqual(origin, 'FUTURE_SIGNAL')
        self.assertEqual(value, policy.baseline)

    def test_expired_row_never_receives_freshness_or_urgency_bonus(self):
        # 过期行（ends <= at）即便 slot 在未来，也不得享受与在期行相同的临期加成。
        policy = SignalPolicy.parse({})
        limits = configure(policy)
        request = Request.parse(QUERY)
        expired = record(base_doc('expired', observed_at=11900, slot_at=12100,
                                  starts=1000, ends=11000))
        expired_value, expired_origin = weight(expired, request, Cohort(), policy, limits)
        live = record(base_doc('live', observed_at=11900, slot_at=12100))
        live_value, _ = weight(live, request, Cohort(), policy, limits)
        self.assertEqual(expired_origin, 'OUTSIDE_VALIDITY')
        self.assertEqual(expired_value, policy.baseline)
        self.assertLess(expired_value, live_value)

    def test_expired_notice_filtered_before_scoring_pipeline(self):
        # 端到端：过期公告不进入候选，自然不可能越过在期版本。
        desk = self.publish([
            addendum_doc('live-addendum', 'high-prec', observed_at=2000),
            base_doc('expired-base', observed_at=11900, slot_at=12100,
                     starts=1000, ends=11000),
        ])
        answer = desk.find(QUERY)
        self.assertEqual(self.keys(desk), ['live-addendum'])
        self.assertGreaterEqual(answer['filtered'].get('OUTSIDE_VALIDITY', 0), 1)
        self.assertNotIn('expired-base', answer['selection_metrics'])

    def test_same_at_keeps_decision_stable_across_replays(self):
        desk = self.publish([
            addendum_doc('addendum-doc', 'high-prec', observed_at=2000),
            base_doc('base-doc', observed_at=11900, slot_at=12100),
        ])
        first = desk.find(QUERY)
        second = desk.find(QUERY | {'request_id': 'replay'})
        self.assertEqual([item['key'] for item in first['items']],
                         [item['key'] for item in second['items']])
        self.assertEqual(first['at'], second['at'])


class TestCitationIntegrity(AuthorityOrderingBase):
    def test_chain_head_keeps_citable_passage_under_urgent_base(self):
        # 字符预算紧张时，权威层优先保证链头补遗的引文不被临期基础说明挤掉。
        policy = {**POLICY, 'selection': {**POLICY['selection'], 'character_budget': 60}}
        desk = self.publish([
            addendum_doc('addendum-doc', 'high-prec', observed_at=2000),
            base_doc('base-doc', observed_at=11900, slot_at=12100),
        ], policy=policy)
        answer = desk.find(QUERY)
        cited = {(line['document'], line['revision']) for line in answer['citations']}
        self.assertTrue(any(document == 'addendum-doc' for document, _ in cited))
        # 引文全部来自最终展示条目，清单外引用不出现。
        shown = {item['key'] for item in answer['items']}
        self.assertTrue({document for document, _ in cited}.issubset(shown))

    def test_citations_only_reference_visible_revision(self):
        desk = self.publish([
            addendum_doc('addendum-doc', 'high-prec', observed_at=2000),
            base_doc('base-doc', observed_at=11900, slot_at=12100),
        ])
        answer = desk.find(QUERY)
        revisions = {item['key']: item['revision'] for item in answer['items']}
        for quote in answer['citations']:
            self.assertEqual(quote['revision'], revisions[quote['document']])
            self.assertEqual(quote['version'], answer['version'])
