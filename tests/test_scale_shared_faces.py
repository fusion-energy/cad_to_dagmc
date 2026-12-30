"""Scaling must keep the faces imprinted solids share shared.

A small box sits on part of a big box's top face. Imprinting splits that face
and the contact patch becomes one face shared by both solids, which DAGMC needs
as a single surface with a sense for each volume. Scaling each solid on its own
gave each its own copy of that face, so geometry imprinted before it was
loaded, and exported with imprint=False, lost the shared surface whenever it
was scaled for the transport-mesher backend.
"""

import cadquery as cq
import h5py
import pytest

from cad_to_dagmc import CadToDagmc
from cad_to_dagmc.core import _scale_together, imprint_assembly


def _imprinted_boxes():
    assembly = cq.Assembly()
    assembly.add(cq.Workplane().box(10, 10, 10))
    assembly.add(cq.Workplane().transformed(offset=(0, 0, 7)).box(4, 4, 4))
    imprinted, _ = imprint_assembly(assembly)
    # newer cadquery returns a plain Shape, which add_cadquery_object does not take
    return cq.Compound(imprinted.wrapped)


def _unique_faces(shapes):
    # Faces() only lists a face shared by two solids once
    return len(cq.Compound.makeCompound(shapes).Faces())


def test_imprinted_boxes_share_a_face():
    """Check the fixture: 6 + 6 faces plus the split ring, less the shared one."""
    solids = _imprinted_boxes().Solids()
    assert len(solids) == 2
    assert _unique_faces(solids) == 12


@pytest.mark.parametrize("scale_factor", [1.0, 2.0, 10.0])
def test_scale_together_keeps_shared_faces(scale_factor):
    solids = _imprinted_boxes().Solids()

    scaled = _scale_together(solids, scale_factor)

    assert _unique_faces(scaled) == _unique_faces(solids)


def test_scale_together_keeps_order_and_scales():
    solids = _imprinted_boxes().Solids()

    scaled = _scale_together(solids, 10.0)

    assert len(scaled) == len(solids)
    for original, result in zip(solids, scaled):
        assert result.Volume() == pytest.approx(original.Volume() * 1000)
    # the originals are left alone
    assert solids[0].Volume() == pytest.approx(1000)


def test_add_cadquery_object_scale_keeps_shared_faces():
    model = CadToDagmc()
    model.add_cadquery_object(
        _imprinted_boxes(), material_tags=["big", "small"], scale_factor=10.0
    )

    assert _unique_faces(model.parts) == 12


def _shared_surfaces(h5m_filename):
    """The surfaces with a volume on both sides."""
    with h5py.File(h5m_filename) as h5m:
        senses = h5m["tstt/tags/GEOM_SENSE_2/values"][()]
    return [sense for sense in senses if all(sense)]


@pytest.mark.parametrize("meshing_backend", ["transport-mesher", "gmsh"])
@pytest.mark.parametrize("scale_at", ["export", "add"])
def test_pre_imprinted_geometry_scaled_has_one_shared_surface(
    tmp_path, meshing_backend, scale_at
):
    """End to end: imprint first, export with imprint=False, scale on the way."""
    if meshing_backend == "transport-mesher":
        pytest.importorskip("transport_mesher")
    model = CadToDagmc()
    model.add_cadquery_object(
        _imprinted_boxes(),
        material_tags=["big", "small"],
        scale_factor=10.0 if scale_at == "add" else 1.0,
    )
    sizing = (
        {"tolerance": 1.0}
        if meshing_backend == "transport-mesher"
        else {"max_mesh_size": 20.0}
    )
    h5m_filename = tmp_path / "dagmc.h5m"

    model.export_dagmc_h5m_file(
        filename=str(h5m_filename),
        meshing_backend=meshing_backend,
        imprint=False,
        scale_factor=10.0 if scale_at == "export" else 1.0,
        **sizing,
    )

    assert len(_shared_surfaces(h5m_filename)) == 1


@pytest.mark.parametrize("imprint, shared", [("partial", 1), (False, 0)])
def test_solids_that_only_touch_are_not_imprinted_when_told_not_to(tmp_path, imprint, shared):
    """Only faces the solids already share are kept shared with imprint=False."""
    pytest.importorskip("transport_mesher")
    model = CadToDagmc()
    model.add_cadquery_object(cq.Workplane().box(10, 10, 10), material_tags=["big"])
    model.add_cadquery_object(
        cq.Workplane().transformed(offset=(0, 0, 7)).box(4, 4, 4), material_tags=["small"]
    )
    h5m_filename = tmp_path / "dagmc.h5m"

    model.export_dagmc_h5m_file(
        filename=str(h5m_filename), meshing_backend="transport-mesher", imprint=imprint
    )

    assert len(_shared_surfaces(h5m_filename)) == shared
