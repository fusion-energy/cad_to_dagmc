"""An assembly already imprinted with Assembly.imprint is not imprinted again.

CadQuery records the imprint in Assembly.imprinted (CadQuery/cadquery#2142)
and clears it when a part is added afterwards. When the model is one
such assembly, the export skips its own imprint, whatever imprint mode it is
given, as the assembly's own imprint has already connected the parts.
"""

import cadquery as cq
import pytest

from cad_to_dagmc import CadToDagmc, core
from cad_to_dagmc.core import imprint_assembly

# TODO drop needs_imprint_tracking once a CadQuery release includes
# CadQuery/cadquery#2142, and pyproject.toml requires that release.
HAS_IMPRINT_TRACKING = hasattr(cq.Assembly(), "imprinted")
needs_imprint_tracking = pytest.mark.skipif(
    not HAS_IMPRINT_TRACKING, reason="CadQuery has no Assembly.imprinted"
)


def _boxes():
    """A small box on part of a big box's top face, which needs imprinting."""
    assembly = cq.Assembly()
    assembly.add(cq.Workplane().box(10, 10, 10), name="big")
    assembly.add(
        cq.Workplane().transformed(offset=(0, 0, 7)).box(4, 4, 4), name="small"
    )
    return assembly


def _apart():
    """Two boxes that do not touch, so skipping the imprint changes nothing."""
    assembly = cq.Assembly()
    assembly.add(cq.Workplane().box(10, 10, 10), name="big")
    assembly.add(
        cq.Workplane().transformed(offset=(30, 0, 0)).box(4, 4, 4), name="small"
    )
    return assembly


@pytest.fixture
def imprints(monkeypatch):
    """Records the imprint each export does: one entry per imprint, either
    backend. The gmsh backend imprints with imprint_assembly, and the
    cad-to-dagmc-mesher backend imprints itself unless given imprint=False."""
    calls = []
    real_imprint_assembly = core.imprint_assembly
    real_mesher = core._mesh_with_cad_to_dagmc_mesher

    def imprint_assembly(*args, **kwargs):
        calls.append(kwargs.get("glue", "partial"))
        return real_imprint_assembly(*args, **kwargs)

    def mesher(*args, **kwargs):
        if kwargs["imprint"] is not False:
            calls.append(kwargs["imprint"])
        return real_mesher(*args, **kwargs)

    monkeypatch.setattr(core, "imprint_assembly", imprint_assembly)
    monkeypatch.setattr(core, "_mesh_with_cad_to_dagmc_mesher", mesher)
    return calls


def _shared_surfaces(h5m_filename):
    pydagmc = pytest.importorskip("pydagmc")
    model = pydagmc.Model(str(h5m_filename))
    return [s for s in model.surfaces if s.forward_volume and s.reverse_volume]


def _export_h5m(model, tmp_path, meshing_backend, **kwargs):
    if meshing_backend == "cad-to-dagmc-mesher":
        pytest.importorskip("cad_to_dagmc_mesher")
    filename = tmp_path / "dagmc.h5m"
    model.export_dagmc_h5m_file(
        filename=str(filename), meshing_backend=meshing_backend, **kwargs
    )
    return filename


@needs_imprint_tracking
@pytest.mark.parametrize("meshing_backend", ["cad-to-dagmc-mesher", "gmsh"])
@pytest.mark.parametrize("imprint", ["partial", "full", None])
def test_imprinted_assembly_is_not_imprinted_again(
    tmp_path, imprints, meshing_backend, imprint
):
    assembly = _boxes().imprint(glue="partial")
    assert assembly.imprinted

    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")
    filename = _export_h5m(model, tmp_path, meshing_backend, imprint=imprint)

    assert imprints == []
    # the assembly's own imprint made the contact one shared surface
    assert len(_shared_surfaces(filename)) == 1


@needs_imprint_tracking
@pytest.mark.parametrize(
    "export",
    ["export_gmsh_mesh_file", "export_unstructured_mesh_file"],
)
def test_other_exports_skip_the_imprint_too(tmp_path, imprints, export):
    model = CadToDagmc()
    model.add_cadquery_object(
        _boxes().imprint(glue="partial"), material_tags="assembly_names"
    )
    suffix = ".msh" if export == "export_gmsh_mesh_file" else ".vtk"
    kwargs = {"meshing_backend": "gmsh"} if suffix == ".vtk" else {}

    getattr(model, export)(filename=str(tmp_path / f"mesh{suffix}"), **kwargs)

    assert imprints == []


@needs_imprint_tracking
@pytest.mark.parametrize("meshing_backend", ["cad-to-dagmc-mesher", "gmsh"])
def test_assembly_changed_after_its_imprint_is_imprinted(
    tmp_path, imprints, meshing_backend
):
    assembly = _boxes().imprint(glue="partial")
    assembly.add(
        cq.Workplane().transformed(offset=(0, 0, -7)).box(4, 4, 4), name="below"
    )
    assert not assembly.imprinted

    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")
    filename = _export_h5m(model, tmp_path, meshing_backend)

    assert imprints == ["partial"]
    assert len(_shared_surfaces(filename)) == 2


@needs_imprint_tracking
def test_subassemblies_imprinted_before_being_added_are_imprinted(imprints, tmp_path):
    """Adding the imprinted subassemblies clears the combined assembly's
    flag, so the export connects them to each other."""
    first = cq.Assembly(name="first")
    first.add(cq.Workplane().box(10, 10, 10), name="a")
    first.add(cq.Workplane().transformed(offset=(10, 0, 0)).box(10, 10, 10), name="b")
    second = cq.Assembly(name="second")
    second.add(cq.Workplane().transformed(offset=(20, 0, 0)).box(10, 10, 10), name="c")
    second.add(cq.Workplane().transformed(offset=(30, 0, 0)).box(10, 10, 10), name="d")
    first.imprint(glue="full")
    second.imprint(glue="full")
    combined = cq.Assembly()
    combined.add(first)
    combined.add(second)
    assert not combined.imprinted

    model = CadToDagmc()
    model.add_cadquery_object(combined, material_tags="assembly_names")
    filename = _export_h5m(model, tmp_path, "gmsh")

    assert imprints == ["partial"]
    assert len(_shared_surfaces(filename)) == 3


@needs_imprint_tracking
@pytest.mark.parametrize("meshing_backend", ["cad-to-dagmc-mesher", "gmsh"])
def test_imprinted_assembly_and_another_object_are_imprinted(
    tmp_path, imprints, meshing_backend
):
    """Separate add_cadquery_object calls are not imprinted against each other."""
    model = CadToDagmc()
    model.add_cadquery_object(
        _boxes().imprint(glue="partial"), material_tags="assembly_names"
    )
    model.add_cadquery_object(
        cq.Workplane().transformed(offset=(0, 0, -7)).box(4, 4, 4).val(),
        material_tags=["below"],
    )
    filename = _export_h5m(model, tmp_path, meshing_backend)

    assert imprints == ["partial"]
    assert len(_shared_surfaces(filename)) == 2


@pytest.mark.parametrize("meshing_backend", ["cad-to-dagmc-mesher", "gmsh"])
def test_assembly_not_imprinted_is_imprinted(tmp_path, imprints, meshing_backend):
    model = CadToDagmc()
    model.add_cadquery_object(_boxes(), material_tags="assembly_names")
    filename = _export_h5m(model, tmp_path, meshing_backend)

    assert imprints == ["partial"]
    assert len(_shared_surfaces(filename)) == 1


# The tests below set Assembly.imprinted by hand, so they run on any CadQuery.


@pytest.mark.parametrize("meshing_backend", ["cad-to-dagmc-mesher", "gmsh"])
def test_the_skip_follows_assembly_imprinted(tmp_path, imprints, meshing_backend):
    assembly = _apart()
    assembly.imprinted = True

    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")
    _export_h5m(model, tmp_path, meshing_backend)

    assert imprints == []


@needs_imprint_tracking
def test_clearing_the_flag_imprints_again(tmp_path, imprints):
    """The documented way to imprint again after a change CadQuery does not
    track, such as moving a part, or to imprint with a different glue."""
    assembly = _boxes().imprint(glue="full")
    # slide the small box along the big box's top, onto a new contact
    assembly.objects["small"].loc = cq.Location((2, 0, 0))
    assert assembly.imprinted
    assembly.imprinted = False

    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")
    filename = _export_h5m(model, tmp_path, "gmsh", imprint="partial")

    assert imprints == ["partial"]
    # the new contact is connected; skipping the imprint would leave none
    assert _shared_surfaces(filename)


def test_the_flag_is_read_when_the_assembly_is_added(tmp_path, imprints):
    """The parts are copied on add, so a later imprint does not reach them."""
    assembly = _apart()
    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")
    assembly.imprinted = True

    _export_h5m(model, tmp_path, "gmsh")

    assert imprints == ["partial"]


def test_imprint_is_still_validated_when_skipped(tmp_path):
    assembly = _apart()
    assembly.imprinted = True
    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")

    with pytest.raises(ValueError, match="imprint must be"):
        model.export_dagmc_h5m_file(
            filename=str(tmp_path / "dagmc.h5m"), imprint="sideways"
        )


def test_a_rejected_object_is_not_recorded():
    """An add that raises leaves no entry, so a later imprinted assembly is
    still the only object."""
    assembly = _apart()
    assembly.imprinted = True
    model = CadToDagmc()
    with pytest.raises(ValueError):
        model.add_cadquery_object(_apart(), material_tags=["only one tag"])
    model.add_cadquery_object(assembly, material_tags="assembly_names")

    assert model._imprint_unless_imprinted("partial") is False


# imprint=False is not checked against Assembly.imprinted: geometry built with
# shared faces, or a single solid, needs no imprint.


def _built_sharing_a_face():
    """The two boxes of _boxes, sharing the face they touch on, in a new
    assembly that Assembly.imprint has not imprinted."""
    big, small = imprint_assembly(_boxes()).Solids()
    assembly = cq.Assembly()
    assembly.add(big, name="big")
    assembly.add(small, name="small")
    return assembly


@pytest.mark.parametrize("meshing_backend", ["cad-to-dagmc-mesher", "gmsh"])
def test_imprint_false_meshes_an_assembly_built_with_shared_faces(
    tmp_path, imprints, meshing_backend
):
    assembly = _built_sharing_a_face()
    assert not getattr(assembly, "imprinted", False)

    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")
    filename = _export_h5m(model, tmp_path, meshing_backend, imprint=False)

    assert imprints == []
    assert len(_shared_surfaces(filename)) == 1


@pytest.mark.parametrize("meshing_backend", ["cad-to-dagmc-mesher", "gmsh"])
def test_imprint_false_meshes_a_single_solid(tmp_path, imprints, meshing_backend):
    pydagmc = pytest.importorskip("pydagmc")
    assembly = cq.Assembly()
    assembly.add(cq.Workplane().box(10, 10, 10), name="only")

    model = CadToDagmc()
    model.add_cadquery_object(assembly, material_tags="assembly_names")
    filename = _export_h5m(model, tmp_path, meshing_backend, imprint=False)

    assert imprints == []
    assert len(pydagmc.Model(str(filename)).volumes) == 1
