"""T061：事件链顺序、机制边门槛与多事件保留。"""

from __future__ import annotations

from panoptes.agent.reasoning import link


def test_nodes_are_ordered_and_labelled() -> None:
    chain = link.build_chain([
        {"t_s": 9.0, "label_zh": "接触", "label_en": "contact", "kind": "observed"},
        {"t_s": 3.0, "label_zh": "前车减速", "label_en": "lead brakes", "kind": "observed"},
        {"t_s": 6.0, "label_zh": "距离缩小", "label_en": "gap closes", "kind": "inferred"},
    ], measurement_available=False)
    assert [node.t_s for node in chain.nodes] == [3.0, 6.0, 9.0]
    assert chain.nodes[1].kind == "inferred"
    assert [edge.relation for edge in chain.edges][:1] == ["before"]


def test_global_measurement_or_observation_count_never_creates_mechanism() -> None:
    single_evidence = [
        {"t_s": 1.0, "label_zh": "减速", "label_en": "brakes",
         "kind": "observed", "evidence_ids": ["obs_a"]},
        {"t_s": 2.0, "label_zh": "接触", "label_en": "contact",
         "kind": "observed", "evidence_ids": []},
    ]
    no_support = link.build_chain(single_evidence, measurement_available=False)
    assert not no_support.mechanism_observed
    assert not any(edge.relation == "triggers" for edge in no_support.edges)

    two_observations = [
        {"t_s": 1.0, "label_zh": "减速", "label_en": "brakes",
         "kind": "observed", "evidence_ids": ["obs_a"]},
        {"t_s": 2.0, "label_zh": "接触", "label_en": "contact",
         "kind": "observed", "evidence_ids": ["obs_b"]},
    ]
    supported = link.build_chain(two_observations, measurement_available=False)
    assert not supported.mechanism_observed
    assert not any(edge.relation == "triggers" for edge in supported.edges)

    with_measure = link.build_chain(single_evidence, measurement_available=True)
    assert not with_measure.mechanism_observed
    assert not any(edge.relation == "triggers" for edge in with_measure.edges)
    assert all(edge.relation == "before" for edge in with_measure.edges)


def test_duplicate_nodes_at_same_time_are_merged() -> None:
    chain = link.build_chain([
        {"t_s": 5.0, "label_zh": "接触", "label_en": "contact"},
        {"t_s": 5.0, "label_zh": "接触", "label_en": "contact"},
    ])
    assert len(chain.nodes) == 1


def test_multi_events_keep_their_gaps() -> None:
    timeline = [
        {"t_start": 2.0, "t_end": 4.0, "event_ids": ["ev1"]},
        {"t_start": 20.0, "t_end": 23.0, "event_ids": ["ev2"]},
    ]
    merged = link.merge_events(timeline)
    assert len(merged) == 2
    assert merged[1]["t_start"] - merged[0]["t_end"] == 16.0


def test_overlapping_candidates_merge_into_one_event() -> None:
    merged = link.merge_events([
        {"t_start": 2.0, "t_end": 4.0, "event_ids": ["ev1"]},
        {"t_start": 3.5, "t_end": 5.0, "event_ids": ["ev2"]},
    ])
    assert len(merged) == 1
    assert merged[0]["event_ids"] == ["ev1", "ev2"]


def test_observed_and_inferred_are_split() -> None:
    chain = link.build_chain([
        {"t_s": 1.0, "label_zh": "看到", "label_en": "seen", "kind": "observed"},
        {"t_s": 2.0, "label_zh": "推断", "label_en": "inferred", "kind": "inferred"},
    ])
    observed, inferred = link.observed_inferred_split(chain)
    assert len(observed) == 1 and len(inferred) == 1
