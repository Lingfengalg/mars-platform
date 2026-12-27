"""Two-stage cross-level association experiment for R1. Not a production patch."""
from collections import defaultdict
from dataclasses import replace
from unittest.mock import patch
import numpy as np

from mars_vision import identity
from mars_vision.fragments import chroma


def contacts(layers, noise):
    """Observed 4-neighbour contact, never an association vote on its own."""
    pairs = set()
    for layer in layers:
        f, ids = layer.frame, layer.ids
        shades = chroma(f.rgb)
        for a, b, focal in [(np.s_[:, :-1],np.s_[:, 1:],f.cam.intrinsics[0]),
                            (np.s_[:-1, :],np.s_[1:, :],f.cam.intrinsics[1])]:
            # The level split may cut a single mask. Do not bridge different masks.
            use = (ids[a]>0) & (ids[b]>0) & (ids[a]!=ids[b]) & (f.labels[a]==f.labels[b])
            if not use.any():
                continue
            dist = np.linalg.norm(f.world[a][use]-f.world[b][use],axis=1)
            pitch = np.minimum(f.depth_mm[a][use], f.depth_mm[b][use])/focal
            same = (dist <= np.maximum(2.6*noise, np.minimum(26., 4.7*pitch)))
            same &= np.linalg.norm(shades[a][use]-shades[b][use],axis=1)<.090
            for i,j in zip(ids[a][use][same],ids[b][use][same]):
                pairs.add((min(int(i),int(j)),max(int(i),int(j))))
    return pairs


def compatible(a,b,parts,connected,links):
    """No supervised signals. A mixed group must not bypass a co-view conflict."""
    def by_view(group):
        views = defaultdict(list)
        for u in group:
            views[parts[u].frame].append(u)
        return views
    x,y = by_view(a),by_view(b)
    shared = x.keys() & y.keys()
    for v in shared:
        labels = {parts[u].mask_no for u in x[v]+y[v]}
        if len(labels) != 1 or 0 in labels:
            return False
        if not any((min(i,j),max(i,j)) in connected for i in x[v] for j in y[v]):
            return False
    if shared:
        return True
    # Count camera pairs, not points or repeated fragments in the same two views.
    pairs = {tuple(sorted((parts[i].frame,parts[j].frame))) for i in a for j in links[i] if j in b}
    return len(pairs)>=2


def conservative_resolve(parts, edges, connected, original):
    within = [e for e in edges if parts[e[1]].level==parts[e[2]].level]
    across = [e for e in edges if parts[e[1]].level!=parts[e[2]].level]
    initial, used, uncertain = original(parts,within)
    groups = dict(enumerate(initial))
    owner = {u:i for i,g in groups.items() for u in g}
    links = defaultdict(set)
    for _,i,j,_ in across:
        links[i].add(j)
        links[j].add(i)
    for _,i,j,weight in across:
        left, right = owner[i],owner[j]
        if left==right:
            continue
        a,b = groups[left],groups[right]
        if not compatible(a,b,parts,connected,links):
            continue
        for u in b:
            owner[u]=left
        groups[left].update(groups.pop(right))
        used.append((i,j,weight))
    return list(groups.values()),used,uncertain


def associate(cap, mode):
    """Keep fragments and camera geometry unchanged; only alter graph linking."""
    if mode=="B0":
        return identity.associate(cap)
    if mode not in ("B1","B2"):
        raise ValueError(mode)
    orig_edges = identity._edges
    def relaxed_edges(parts, votes, relaxed):
        return orig_edges({i:replace(p,level=0) for i,p in parts.items()},votes,relaxed)
    with patch.object(identity,"_edges",relaxed_edges):
        if mode=="B1":
            return identity.associate(cap)
        layer_cache = []
        orig_fragments = identity.fragments
        orig_resolve = identity._resolve
        def collect(*args,**kwargs):
            result = orig_fragments(*args,**kwargs)
            layer_cache.extend(result)
            return result
        def check_groups(parts, edges):
            return conservative_resolve(parts,edges,contacts(layer_cache,cap.noise_mm),orig_resolve)
        with patch.object(identity,"fragments",collect),patch.object(identity,"_resolve",check_groups):
            result = identity.associate(cap)
    # A track with more than one level must not be used to infer physical support.
    for tr in result.tracks:
        if len({n.level for n in tr.nodes}) > 1:
            tr.flags.append("mixed_level_unverified")
    return result
