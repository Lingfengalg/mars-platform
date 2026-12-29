"""#15 is an opt-in association experiment, not a change to the storage default."""
from types import SimpleNamespace

import numpy as np
import pytest

from mars_vision import identity, occlusion


def pair(monkeypatch, *, other_frame=1, other_level=1, support=20):
    xyz = np.repeat([[10.0, 10.0, 30.0]], 100, axis=0)
    cap = SimpleNamespace(noise_mm=2.0, validate=lambda: None)
    parts = [SimpleNamespace(idx=idx, frame=view, level=level, mask_no=idx,
                             xyz=xyz, color=np.ones(3))
             for idx, view, level in [(1, 0, 0), (2, other_frame, other_level)]]
    layers = [SimpleNamespace(fragments=[p], ids=np.array([p.idx]), core=np.array([p.idx]))
              for p in parts]
    votes = np.zeros((3, 3), dtype=int)
    votes[1, 2] = votes[2, 1] = support
    monkeypatch.setattr(identity, "interfaces", lambda _: ["plane retained"])
    monkeypatch.setattr(identity, "fragments", lambda *_: layers)
    monkeypatch.setattr(identity, "_overlaps", lambda *_: (votes, votes))
    return cap


def test_cross_level_requires_explicit_opt_in(monkeypatch):
    cap = pair(monkeypatch)
    assert len(identity.associate(cap).tracks) == 2
    assert len(identity.associate(cap, allow_cross_level=False).tracks) == 2
    result = identity.associate(cap, allow_cross_level=True)
    assert result.planes == ["plane retained"]
    assert len(result.tracks) == 1
    assert result.tracks[0].flags == ["mixed_level_unverified"]
    assert {node.level for node in result.tracks[0].nodes} == {0, 1}
    # A mixed-level track cannot be used as a support or a child.
    other = SimpleNamespace(views={0, 1}, flags=[], points=np.array([[10., 10., 30.]]),
                            nodes=[SimpleNamespace(level=1)], key=5)
    result.tracks.append(other)
    plane = SimpleNamespace(height=30., polygon=np.array([[0., 0.], [50., 50.]]), views=2)
    monkeypatch.setattr(occlusion, "distinct_planes", lambda *_: [(0, plane)])
    assert occlusion.possible_stacks(cap, result) == []
    result.tracks[0].flags.clear()
    assert len(occlusion.possible_stacks(cap, result)) == 1


def test_original_same_level_match_preserved(monkeypatch):
    cap = pair(monkeypatch, other_level=0)
    for option in (False, True):
        result = identity.associate(cap, allow_cross_level=option)
        assert len(result.tracks) == 1 and not result.tracks[0].flags


@pytest.mark.parametrize("changes", [{"other_frame": 0}, {"support": 0}])
def test_no_same_frame_or_unsupported_links(monkeypatch, changes):
    cap = pair(monkeypatch, **changes)
    assert len(identity.associate(cap, allow_cross_level=True).tracks) == 2


def test_text_flag_does_not_enable_experiment(monkeypatch):
    with pytest.raises(TypeError, match="allow_cross_level"):
        identity.associate(pair(monkeypatch), allow_cross_level="false")
