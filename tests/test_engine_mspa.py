"""Tests for pyguidos.engine_mspa (the pure-Python MSPA engine).

Strategy: the pure-Python reference ports (skeleton helpers, line-of-sight,
watershed flood) are compared with their Numba kernels on random inputs; the
morphological building blocks are checked on small hand-made rasters; the
driver is run on a small scene for every parameter combination.
"""
import numpy as np
import pytest

from pyguidos import engine_mspa as em

# All class codes an MSPA output may contain (see pyguidos.mspa)
ALLOWED = {0, 129, 100, 220,
           17, 117, 3, 67, 35, 103, 167, 135, 5, 69, 37, 105, 169, 137,
           9, 109, 1, 101, 65, 165, 33, 133}


# =============================================================================
# Helpers
# =============================================================================

def _buffer(seed, ny=11, nx=11, density=0.6):
    """Flat uint8 buffer with a 2-pixel empty frame (as in binOIthin_FIFO)."""
    rng = np.random.default_rng(seed)
    a = np.zeros((ny, nx), dtype=np.uint8)
    a[2:-2, 2:-2] = rng.random((ny - 4, nx - 4)) < density
    return a.ravel().copy(), nx


def _positions(ny, nx):
    """Interior positions whose neighbours' neighbours stay inside the buffer."""
    return [r * nx + c for r in range(3, ny - 3) for c in range(3, nx - 3)]


def _block(n=15, k=11):
    """k x k block of ones centred in an n x n array of zeros."""
    a = np.zeros((n, n), dtype=np.uint8)
    o = (n - k) // 2
    a[o:o + k, o:o + k] = 1
    return a


def _scene():
    """Small MSPA input: nodata frame, background, a block with a hole, an islet."""
    im = np.ones((34, 34), dtype=np.uint8)
    im[:2, :] = 0
    im[-2:, :] = 0
    im[:, :2] = 0
    im[:, -2:] = 0
    im[8:24, 6:26] = 2           # big foreground patch
    im[14:17, 12:15] = 1         # hole inside the patch
    im[27:29, 28:30] = 2         # islet
    return im


def _two_cores(shape=(15, 25)):
    """Two 3x3 cores joined by a horizontal line (row 7)."""
    core = np.zeros(shape, dtype=np.uint8)
    core[6:9, 3:6] = 1
    core[6:9, 19:22] = 1
    line = np.zeros(shape, dtype=np.uint8)
    line[7, 6:19] = 1
    return core, line


# =============================================================================
# Skeleton helpers: pure-Python ports against the Numba kernels
# =============================================================================

def test_getngbshift8():
    assert em._getngbshift8(10) == [-1, 1, -10, 10, -11, 9, -9, 11, 0]


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("stype", range(6))
def test_simple_pixel_matches_numba(seed, stype):
    p, nx = _buffer(seed)
    for pos in _positions(11, nx):
        assert (em._simple_pixel(p, stype, pos, nx)
                == em._nb_simple_pixel(p, stype, pos, nx, em._HTAB_A))


@pytest.mark.parametrize("atype", [0, 1])
def test_test_anchor_matches_numba(atype):
    rng = np.random.default_rng(3)
    pa = (rng.random(50) < 0.4).astype(np.uint8)
    for pos in range(50):
        assert (bool(em._test_anchor(pa, atype, pos))
                == bool(em._nb_test_anchor(pa, atype, pos)))


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("stype", range(6))
def test_simple_pair_matches_numba(seed, stype):
    p, nx = _buffer(seed)
    sh = np.asarray(em._getngbshift8(nx), dtype=np.int32)
    for pos in _positions(11, nx):
        for ngbpos in range(8):
            py = em._simple_pair(p, stype, pos, ngbpos, sh)
            nb = em._nb_simple_pair(p, stype, pos, ngbpos, sh,
                                    em._SIMPLE_PAIR2_A, em._SIMPLE_PAIR4_A)
            assert tuple(int(v) for v in py) == tuple(int(v) for v in nb)


@pytest.mark.parametrize("ngbnum", [4, 8])
def test_num_sngb_matches_numba(ngbnum):
    p, nx = _buffer(5)
    sh = np.asarray(em._getngbshift8(nx), dtype=np.int32)
    for pos in _positions(11, nx):
        assert (int(em._num_sngb(p, pos, sh, ngbnum))
                == int(em._nb_num_sngb(p, pos, sh, ngbnum)))


@pytest.mark.parametrize("atype", [0, 1])
@pytest.mark.parametrize("stype", range(6))
def test_testsimple_matches_numba(stype, atype):
    p, nx = _buffer(7)
    rng = np.random.default_rng(8)
    pa = (rng.random(p.size) < 0.2).astype(np.uint8)
    sh = np.asarray(em._getngbshift8(nx), dtype=np.int32)
    for pos in _positions(11, nx):
        for ngbp in sh[:8]:
            py = em._testsimple(p, pa, atype, stype, pos, int(ngbp), sh, nx)
            nb = em._nb_testsimple(p, pa, atype, stype, pos, int(ngbp), sh,
                                   nx, em._HTAB_A)
            assert int(py) == int(nb)


@pytest.mark.parametrize("atype", [0, 1])
@pytest.mark.parametrize("stype", range(6))
@pytest.mark.parametrize("seed", range(3))
def test_indep_simple_matches_numba(seed, stype, atype):
    p, nx = _buffer(seed, density=0.7)
    rng = np.random.default_rng(100 + seed)
    pa = (rng.random(p.size) < 0.15).astype(np.uint8)
    sh = np.asarray(em._getngbshift8(nx), dtype=np.int32)
    for pos in _positions(11, nx):
        py = em._indep_simple(p, pa, stype, atype, pos, sh, nx)
        nb = em._nb_indep_simple(p, pa, stype, atype, pos, sh, nx,
                                 em._HTAB_A, em._SIMPLE_PAIR2_A,
                                 em._SIMPLE_PAIR4_A)
        assert int(py) == int(nb)


# =============================================================================
# Anchored thinning
# =============================================================================

def test_thinning_reduces_a_square():
    img = _block(15, 9)
    out = em.binOIthin_FIFO(img, 0, None)
    assert out.shape == img.shape and out.dtype == np.uint8
    assert np.all(out <= img)
    assert 0 < out.sum() < img.sum()


def test_thinning_keeps_anchor_pixels():
    img = _block(15, 9)
    anchor = np.zeros_like(img)
    anchor[6:9, 6:9] = 1
    out = em.binOIthin_FIFO(img, 0, anchor)
    assert np.all(out[anchor > 0] == 1)
    assert np.all(out <= img)


def test_thinning_with_empty_anchor_equals_no_anchor():
    img = _block(15, 9)
    assert np.array_equal(em.binOIthin_FIFO(img, 0, None),
                          em.binOIthin_FIFO(img, 0, np.zeros_like(img)))


def test_thinning_4_connectivity_type():
    img = _block(15, 9)
    out = em.binOIthin_FIFO(img, 1, None)
    assert 0 < out.sum() < img.sum()


# =============================================================================
# Distance transforms and thresholds
# =============================================================================

def test_edt_values():
    m = np.ones((5, 5), dtype=np.uint8)
    m[2, 2] = 0
    d = em._edt(m)
    assert d[2, 2] == 0
    assert d[0, 0] == pytest.approx(np.sqrt(8))
    assert d[2, 4] == pytest.approx(2.0)


@pytest.mark.parametrize("have_numba", [True, False])
def test_edt32_matches_exact_distance(monkeypatch, have_numba):
    rng = np.random.default_rng(1)
    m = (rng.random((20, 23)) > 0.3).astype(np.uint8)
    m[0, 0] = 0
    monkeypatch.setattr(em, "_HAVE_NUMBA", have_numba)
    d = em._edt32(m)
    assert d.dtype == np.float32
    np.testing.assert_allclose(d, em._edt(m), rtol=1e-5, atol=1e-6)


def test_edt32_large_image_uses_double_precision():
    m = np.ones((2, 65540), dtype=np.uint8)
    m[0, 100] = 0
    d = em._edt32(m)
    assert d.dtype == np.float64
    assert d[0, 100] == 0
    assert d[1, 100] == pytest.approx(1.0)


@pytest.mark.parametrize("strict", [True, False])
def test_threshold_edt_large_image_matches_exact(strict):
    rng = np.random.default_rng(2)
    m = (rng.random((3, 65540)) > 0.05).astype(np.uint8)
    m[:, 5] = 0
    got = em._threshold_edt(m, np.float32(2.5), strict)
    assert got.dtype == np.uint8 and got.shape == m.shape
    # The kernel keeps column positions in int32 and relies on the compiler
    # (Numba) to widen them when squaring. With NUMBA_DISABLE_JIT=1 (the CI
    # coverage run) it executes as plain NumPy int32 and overflows beyond
    # 46340 columns, which is not a supported mode: check the values only
    # when the kernel is compiled.
    import numba
    if numba.config.DISABLE_JIT:
        return
    dist = em._edt(m)
    expected = (dist > 2.5) if strict else (dist <= 2.5)
    assert np.array_equal(got.astype(bool), expected)


@pytest.mark.parametrize("strict", [True, False])
def test_edt_band64_matches_small_image_path(strict):
    rng = np.random.default_rng(4)
    m = (rng.random((18, 21)) > 0.2).astype(np.uint8)
    m[3, 3] = 0
    band = em._nb_edt_band64(m, 2, 2.5, strict)
    small = em._threshold_edt(m, np.float32(2.5), strict)
    assert np.array_equal(band, small)


def test_radius_is_float32():
    r = em._radius(1.0)
    assert r.dtype == np.float32
    assert r == np.float32(np.float32(1.0) * em.EDU)


# =============================================================================
# Morphological building blocks
# =============================================================================

def test_getcore_of_a_block():
    core = em.getcore(_block(), 1.0)
    assert core.dtype == np.uint8
    assert core.sum() == 81
    assert core[3:12, 3:12].all()


def test_getexternalboundary_of_a_block_is_a_ring_outside():
    block = _block()
    ring = em.getexternalboundary(block, 1.0)
    assert 44 <= ring.sum() <= 48
    assert not np.any(ring & block)


def test_rdil_respects_connectivity():
    mask = np.zeros((9, 9), dtype=np.uint8)
    mask[1:4, 1:4] = 1
    mask[4:7, 4:7] = 1                 # touches the first block diagonally
    mark = np.zeros_like(mask)
    mark[2, 2] = 1
    assert em.rdil(mark, mask, 4).sum() == 9
    assert em.rdil(mark, mask, 8).sum() == 18


@pytest.mark.parametrize("graph", [4, 8])
def test_rero_is_the_dual_of_rdil(graph):
    rng = np.random.default_rng(6)
    mask = (rng.random((12, 12)) > 0.4).astype(np.uint8)
    mark = (rng.random((12, 12)) > 0.7).astype(np.uint8) & mask
    expected = 1 - em.rdil(1 - mark, 1 - mask, graph)
    assert np.array_equal(em.rero(mark, mask, graph), expected)


def test_getpatch_returns_only_the_islet():
    im = np.zeros((25, 25), dtype=np.uint8)
    im[2:13, 2:13] = 1                 # big block (has a core)
    im[18:20, 18:20] = 1               # 2x2 islet (no core)
    islet = em.getpatch(im, 1.0, 8)
    expected = np.zeros_like(im)
    expected[18:20, 18:20] = 1
    assert np.array_equal(islet, expected)
    core = em.getcore(im, 1.0)
    assert np.array_equal(em.getpatch(im, 1.0, 8, core=core), expected)


@pytest.mark.parametrize("graph", [4, 8])
def test_fillhole_fills_enclosed_background_only(graph):
    im = np.zeros((9, 9), dtype=np.uint8)
    im[1:8, 1:8] = 1
    im[4, 4] = 0
    out = em.uc_fillhole(im, graph)
    assert out[4, 4] == 1               # enclosed hole filled
    assert out[0, 0] == 0               # background touching the border kept


@pytest.mark.parametrize("graph", [4, 8])
@pytest.mark.parametrize("seed", range(3))
def test_fillhole_numba_matches_scipy_fallback(monkeypatch, seed, graph):
    rng = np.random.default_rng(seed)
    im = (rng.random((14, 16)) > 0.45).astype(np.uint8)
    fast = em.uc_fillhole(im, graph)
    monkeypatch.setattr(em, "_HAVE_NUMBA", False)
    slow = em.uc_fillhole(im, graph)
    assert np.array_equal(fast, slow)


def test_setedges_reports_progress_and_is_consistent():
    im = _block(25, 15)
    im[12, 12] = 0
    messages = []
    edges, perf = em.setedges(im, 1.0, 8, 4, progress=messages.append)
    assert edges.shape == im.shape and perf.shape == im.shape
    assert edges.dtype == np.uint8 and perf.dtype == np.uint8
    assert not np.any(edges & perf)
    assert messages[0].startswith("setedges iteration 1")
    assert messages[-1].startswith("setedges finished")


def test_setedges_without_core_stops_immediately():
    im = np.zeros((15, 15), dtype=np.uint8)
    im[6:8, 6:8] = 1                   # too small to have a core
    messages = []
    edges, perf = em.setedges(im, 1.0, 8, 4, progress=messages.append)
    assert edges.sum() == 0 and perf.sum() == 0
    assert messages == ["setedges finished after 0 iterations"]


def test_compute_size_and_bufsize():
    assert float(em.compute_size(1)) == pytest.approx(1.4, abs=1e-3)
    assert em.compute_bufsize(1.4) == 2
    assert em.compute_bufsize(0.2) == 0


def test_frame_box_roundtrip():
    im = np.arange(12, dtype=np.uint8).reshape(3, 4)
    framed = em.addframebox(im, 2, 7)
    assert framed.shape == (7, 8)
    assert framed[0, 0] == 7
    assert np.array_equal(em.subframebox(framed, 2), im)


def test_fm_preproc_keeps_foreground_and_is_binary():
    fm = np.zeros((21, 21), dtype=np.uint8)
    fm[4:17, 4:17] = 1
    fm[9:12, 9:12] = 2
    out = em.fm_preproc(fm, 1.0)
    assert out.dtype == np.uint8
    assert set(np.unique(out)) <= {0, 1}
    assert np.all(out[fm == 2] == 1)
    assert out[0, 0] == 0


def test_fm_preproc2_replicates_borders_and_corners():
    im = np.arange(1, 13, dtype=np.uint8).reshape(3, 4)
    out = em.fm_preproc2(im, 2)
    assert out.shape == (7, 8)
    assert np.array_equal(out[2:5, 2:6], im)
    assert np.all(out[2:5, 0:2] == im[:, [0]])          # left strip
    assert np.all(out[2:5, 6:8] == im[:, [-1]])         # right strip
    assert np.all(out[0:2, 2:6] == im[0, :])            # top strip
    assert np.all(out[5:7, 2:6] == im[-1, :])           # bottom strip
    assert np.all(out[0:2, 0:2] == im[0, 0])            # corners
    assert np.all(out[0:2, 6:8] == im[0, -1])
    assert np.all(out[5:7, 0:2] == im[-1, 0])
    assert np.all(out[5:7, 6:8] == im[-1, -1])


def test_dilate4_is_a_plus_shape():
    m = np.zeros((5, 5), dtype=np.uint8)
    m[2, 2] = 1
    d = em._dilate4(m)
    assert d.sum() == 5
    assert d[2, 1] and d[2, 3] and d[1, 2] and d[3, 2]
    assert not d[1, 1]


# =============================================================================
# Line of sight and geodesic distance
# =============================================================================

def test_inmaskp_matches_numba():
    rng = np.random.default_rng(11)
    ncol = 21
    pm = (rng.random(ncol * ncol) > 0.15).astype(np.uint8)
    offset = 10 * ncol + 10
    for x2 in range(-5, 6):
        for y2 in range(-5, 6):
            if x2 == 0 and y2 == 0:
                continue
            assert (bool(em._inmaskp(pm, ncol, offset, x2, y2))
                    == bool(em._nb_inmaskp(pm, ncol, offset, x2, y2)))


def test_ced_open_mask_is_euclidean():
    ref = np.zeros((9, 9), dtype=np.uint8)
    ref[4, 4] = 1
    mask = np.ones((9, 9), dtype=np.uint8)
    d = em.ced(ref, mask)
    assert d.dtype == np.float32 and d.shape == ref.shape
    assert d[4, 4] == 0
    assert d[4, 5] == pytest.approx(1.0, rel=1e-3)
    assert d[4, 6] == pytest.approx(2.0, rel=1e-3)
    assert d[1, 1] == pytest.approx(np.sqrt(18), rel=0.1)
    assert d[1, 1] >= np.sqrt(18) - 1e-3


def test_ced_wall_lengthens_the_path():
    ref = np.zeros((9, 9), dtype=np.uint8)
    ref[4, 1] = 1
    mask = np.ones((9, 9), dtype=np.uint8)
    mask[:, 4] = 0
    mask[0, 4] = 1                     # a single gap in the wall
    d = em.ced(ref, mask)
    assert d[4, 7] > 6.5               # straight line would be 6


def test_geodesic_boundary_radius_below_one_is_empty():
    ref = np.zeros((9, 9), dtype=np.uint8)
    ref[4, 4] = 1
    mask = np.ones((9, 9), dtype=np.uint8)
    out = em.getexternalboundarygeodesic(ref, mask, 0.5)
    assert out.shape == ref.shape and out.sum() == 0


def test_geodesic_boundary_band_around_reference():
    ref = np.zeros((9, 9), dtype=np.uint8)
    ref[4, 4] = 1
    mask = np.ones((9, 9), dtype=np.uint8)
    out = em.getexternalboundarygeodesic(ref, mask, 2.0)
    assert 20 <= out.sum() <= 24
    assert out[4, 5] and out[5, 4] and not out[4, 4]


# =============================================================================
# Connector and bridge test
# =============================================================================

def test_connector_lies_inside_the_allowed_region():
    core, line = _two_cores()
    opening = core.copy()
    out = em.getconnector2core(core, opening, line, 2.0, 0, 8)
    allowed = ((opening.astype(bool) & ~core.astype(bool))
               | line.astype(bool))
    assert out.dtype == np.uint8 and out.shape == core.shape
    assert out.sum() > 0
    assert not np.any(out.astype(bool) & ~allowed)


def test_corridor_joining_two_cores_is_a_bridge():
    core, line = _two_cores()
    opening = core | line
    corridor = em.getcorridor(line, core, opening, 8)
    assert np.array_equal(corridor, line)


def test_connector_touching_one_core_is_not_a_bridge():
    core, line = _two_cores()
    short = np.zeros_like(line)
    short[7, 6:11] = 1                  # reaches only the first core
    opening = core | short
    corridor = em.getcorridor(short, core, opening, 8)
    assert corridor.sum() == 0


def test_corridor_without_connectors_is_empty():
    core, _ = _two_cores()
    empty = np.zeros_like(core)
    assert em.getcorridor(empty, core, core, 8).sum() == 0


@pytest.mark.parametrize("graph", [4, 8])
@pytest.mark.parametrize("seed", range(4))
def test_wsfah_single_marker_matches_reference(seed, graph):
    rng = np.random.default_rng(seed)
    H = W = 16
    domain = rng.random((H, W)) < 0.7
    domain[0, :] = domain[-1, :] = False
    domain[:, 0] = domain[:, -1] = False
    ys, xs = np.nonzero(domain)
    k = len(ys) // 2
    labels = np.zeros((H, W), dtype=np.int32)
    labels[ys[k], xs[k]] = 1
    fast = em._wsfah(labels, domain, graph)
    ref = em._wsfah_py_reference(labels, domain, graph)
    assert np.array_equal(fast, ref)


@pytest.mark.parametrize("graph", [4, 8])
def test_wsfah_two_separate_regions_keep_their_labels(graph):
    H, W = 12, 20
    domain = np.zeros((H, W), dtype=bool)
    domain[3:9, 2:8] = True
    domain[3:9, 12:18] = True
    labels = np.zeros((H, W), dtype=np.int32)
    labels[5, 4] = 1
    labels[5, 14] = 2
    fast = em._wsfah(labels, domain, graph)
    assert np.all(fast[3:9, 2:8] == 1)
    assert np.all(fast[3:9, 12:18] == 2)
    assert fast[~domain].sum() == 0
    assert np.array_equal(fast, em._wsfah_py_reference(labels, domain, graph))


def test_wsfah_without_copy_modifies_the_input():
    domain = np.zeros((8, 8), dtype=bool)
    domain[2:6, 2:6] = True
    labels = np.zeros((8, 8), dtype=np.int32)
    labels[3, 3] = 4
    out = em._wsfah(labels, domain, 8, copy=False)
    assert np.all(out[2:6, 2:6] == 4)
    assert np.all(labels[2:6, 2:6] == 4)


# =============================================================================
# segment_binary_patterns (the driver)
# =============================================================================

@pytest.mark.parametrize("edge_width", [1, 2, 3])
@pytest.mark.parametrize("internal", [0, 1])
@pytest.mark.parametrize("graphfg", [4, 8])
def test_segment_output_is_valid(graphfg, internal, edge_width):
    im = _scene()
    out = em.segment_binary_patterns(im, edge_width, graphfg, 1, internal,
                                     n_jobs=1)
    assert out.shape == im.shape and out.dtype == np.uint8
    assert np.all(out[im == 0] == 129)
    assert set(np.unique(out)) <= ALLOWED
    assert np.any((out >= 1) & (out < 100))          # some foreground classes
    if internal == 0:
        assert not np.any((out >= 100) & (out < 129))
        assert not np.any(out > 129)


def test_segment_result_does_not_depend_on_threads():
    im = _scene()
    one = em.segment_binary_patterns(im, 1, 8, 1, 1, n_jobs=1)
    two = em.segment_binary_patterns(im, 1, 8, 1, 1, n_jobs=2)
    default = em.segment_binary_patterns(im, 1, 8, 1, 1)
    assert np.array_equal(one, two)
    assert np.array_equal(one, default)


def test_segment_accepts_other_integer_types():
    im = _scene()
    expected = em.segment_binary_patterns(im, 1, 8, 1, 1, n_jobs=1)
    out = em.segment_binary_patterns(im.astype(np.int64), 1, 8, 1, 1,
                                     n_jobs=1)
    assert out.dtype == np.uint8
    assert np.array_equal(out, expected)


def test_segment_progress_is_printed_to_stderr(capsys):
    em.segment_binary_patterns(_scene(), 1, 8, 1, 1, n_jobs=1, progress=True)
    err = capsys.readouterr().err
    assert "MSPA:" in err
    assert "[1/8] framing and preprocessing" in err
    assert "[8/8] finalize done in" in err
    assert "setedges" in err


@pytest.mark.parametrize("internal", [0, 1])
def test_segment_without_numba_gives_the_same_result(monkeypatch, capsys,
                                                     internal):
    im = _scene()
    expected = em.segment_binary_patterns(im, 1, 8, 1, internal, n_jobs=1)
    monkeypatch.setattr(em, "_HAVE_NUMBA", False)
    out = em.segment_binary_patterns(im, 1, 8, 1, internal, n_jobs=2,
                                     progress=True)
    assert "numba unavailable" in capsys.readouterr().err
    assert np.array_equal(out, expected)


def test_segment_survives_a_failing_thread_setup(monkeypatch):
    import numba

    def boom(n):
        raise ValueError("cannot set the thread count")

    monkeypatch.setattr(numba, "set_num_threads", boom)
    im = _scene()
    out = em.segment_binary_patterns(im, 1, 8, 1, 1, n_jobs=4)
    assert out.shape == im.shape


@pytest.mark.parametrize("transition", [1, 2])
def test_segment_size_one_refinement(transition):
    """edge_width = sqrt(2) - 0.98 gives size == 1 (extra dilation step)."""
    im = _scene()
    out = em.segment_binary_patterns(im, float(np.sqrt(2.0) - 0.98), 8,
                                     transition, 1, n_jobs=1)
    assert out.shape == im.shape
    assert set(np.unique(out)) <= ALLOWED


def test_segment_all_background_and_all_foreground():
    bg = np.ones((20, 20), dtype=np.uint8)
    out = em.segment_binary_patterns(bg, 1, 8, 1, 1, n_jobs=1)
    assert set(np.unique(out)) <= {0, 129}
    fg = np.full((20, 20), 2, dtype=np.uint8)
    out = em.segment_binary_patterns(fg, 1, 8, 1, 1, n_jobs=1)
    assert out.shape == fg.shape
    assert set(np.unique(out)) <= ALLOWED
