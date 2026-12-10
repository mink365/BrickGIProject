"""Import open-source 3D showcase assets and populate switchable GI test cases
in /Game/Maps/L_Sponza_BrickGI for interactive Mac Editor PIE testing.

Test cases created (switchable via BrickGI Debug UI dropdown):
  0: Daylight Sponza (default sunlit baseline)
  1: Emissive Materials (Bunny, Torus, Dragon, Teapot, Red Gallery Light in dark hall)
  2: Emissive Area Light (Textured Mountain Landscape display + reflective checkerboard floor)
  3: Teaser: Jade Dragon (Giant jade Stanford Dragon centerpiece)
  4: Teaser: Material Trio (Chrome Sphere + Jade Dragon + Gold Happy Buddha + Rough Mirror)

Run via UE 5.8 Mac Editor-Cmd:
  /Volumes/Dev/UnrealEngine/Engine/Binaries/Mac/UnrealEditor-Cmd \
    /Users/ruikou/Workspace/GI/BrickGIProject/BrickGIProject.uproject \
    -unattended -nop4 -nosplash \
    -ExecutePythonScript="/Users/ruikou/Workspace/GI/BrickGIProject/Scripts/setup_sponza_showcase.py"
"""
import os
import unreal

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(REPO_ROOT, "RawAssets", "Showcase")
NORM_DIR = os.path.join(RAW_DIR, "Normalized")

DEST_MESH_PATH = "/Game/Showcase/Meshes"
DEST_TEX_PATH = "/Game/Showcase/Textures"
DEST_MAT_PATH = "/Game/Showcase/Materials"
MAP_PATH = "/Game/Maps/L_Sponza_BrickGI"

SHOWCASE_TAGS = [
    "Case_Daylight",
    "Case_EmissiveMaterials",
    "Case_AreaLight",
    "Case_TeaserDragon",
    "Case_TeaserTrio",
    "ShowcaseGenerated",
]


def import_static_mesh(file_path, dest_path, asset_name):
    full_asset = f"{dest_path}/{asset_name}"
    if unreal.EditorAssetLibrary.does_asset_exist(full_asset):
        sm = unreal.EditorAssetLibrary.load_asset(full_asset)
        if isinstance(sm, unreal.StaticMesh):
            unreal.log(f"[Showcase] Reusing existing mesh: {full_asset}")
            return sm

    if not os.path.exists(file_path):
        raise RuntimeError(f"Missing raw mesh file: {file_path}")

    task = unreal.AssetImportTask()
    task.filename = file_path
    task.destination_path = dest_path
    task.destination_name = asset_name
    task.automated = True
    task.save = True
    task.replace_existing = True
    task.replace_existing_settings = True

    # Configure FBX/OBJ import options so meshes import as clean single StaticMeshes without re-rotating
    opts = unreal.FbxImportUI()
    opts.import_mesh = True
    opts.import_textures = False
    opts.import_materials = False
    opts.import_as_skeletal = False
    opts.static_mesh_import_data.combine_meshes = True
    opts.static_mesh_import_data.auto_generate_collision = False
    opts.static_mesh_import_data.remove_degenerates = False
    task.options = opts

    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    sm = unreal.EditorAssetLibrary.load_asset(full_asset)
    if not isinstance(sm, unreal.StaticMesh):
        # Fallback: find any newly imported StaticMesh matching stem
        for candidate in unreal.EditorAssetLibrary.list_assets(dest_path, recursive=False):
            if asset_name.lower() in candidate.lower():
                obj = unreal.EditorAssetLibrary.load_asset(candidate)
                if isinstance(obj, unreal.StaticMesh):
                    sm = obj
                    break
    if not isinstance(sm, unreal.StaticMesh):
        raise RuntimeError(f"Failed to import StaticMesh from {file_path} -> {full_asset}")

    # Enable CPU access for BrickGI Compute Voxelizer & disable Nanite for Mobile/ES3_1 compatibility
    try:
        sm.set_editor_property("allow_cpu_access", True)
    except Exception as e:
        unreal.log_warning(f"[Showcase] allow_cpu_access warning on {asset_name}: {e}")
    try:
        ns = sm.get_editor_property("nanite_settings")
        if ns.get_editor_property("enabled"):
            ns.set_editor_property("enabled", False)
            sm.set_editor_property("nanite_settings", ns)
    except Exception:
        pass

    unreal.EditorAssetLibrary.save_loaded_asset(sm, only_if_is_dirty=False)
    b = sm.get_bounding_box()
    unreal.log(
        f"[Showcase] Imported {asset_name}: bounds=({b.min.x:.1f},{b.min.y:.1f},{b.min.z:.1f}).."
        f"({b.max.x:.1f},{b.max.y:.1f},{b.max.z:.1f})"
    )
    return sm


def import_texture(file_path, dest_path, asset_name):
    full_asset = f"{dest_path}/{asset_name}"
    if unreal.EditorAssetLibrary.does_asset_exist(full_asset):
        tex = unreal.EditorAssetLibrary.load_asset(full_asset)
        if isinstance(tex, unreal.Texture2D):
            unreal.log(f"[Showcase] Reusing existing texture: {full_asset}")
            return tex

    if not os.path.exists(file_path):
        raise RuntimeError(f"Missing texture file: {file_path}")

    task = unreal.AssetImportTask()
    task.filename = file_path
    task.destination_path = dest_path
    task.destination_name = asset_name
    task.automated = True
    task.save = True
    task.replace_existing = True
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])

    tex = unreal.EditorAssetLibrary.load_asset(full_asset)
    if not isinstance(tex, unreal.Texture2D):
        raise RuntimeError(f"Failed to import Texture2D: {full_asset}")
    unreal.EditorAssetLibrary.save_loaded_asset(tex, only_if_is_dirty=False)
    unreal.log(f"[Showcase] Imported texture: {full_asset}")
    return tex


def get_or_create_material(name):
    full_path = f"{DEST_MAT_PATH}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(full_path):
        mat = unreal.EditorAssetLibrary.load_asset(full_path)
        if isinstance(mat, unreal.Material):
            unreal.MaterialEditingLibrary.delete_all_material_expressions(mat)
            return mat
    factory = unreal.MaterialFactoryNew()
    mat = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, DEST_MAT_PATH, unreal.Material, factory)
    return mat


def create_or_update_mi(name, parent_mat, vec_params=None, scalar_params=None, tex_params=None):
    full_path = f"{DEST_MAT_PATH}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(full_path):
        mi = unreal.EditorAssetLibrary.load_asset(full_path)
    else:
        factory = unreal.MaterialInstanceConstantFactoryNew()
        mi = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, DEST_MAT_PATH, unreal.MaterialInstanceConstant, factory
        )
    unreal.MaterialEditingLibrary.set_material_instance_parent(mi, parent_mat)
    if vec_params:
        for k, v in vec_params.items():
            unreal.MaterialEditingLibrary.set_material_instance_vector_parameter_value(mi, k, v)
    if scalar_params:
        for k, v in scalar_params.items():
            unreal.MaterialEditingLibrary.set_material_instance_scalar_parameter_value(mi, k, float(v))
    if tex_params:
        for k, v in tex_params.items():
            unreal.MaterialEditingLibrary.set_material_instance_texture_parameter_value(mi, k, v)
    unreal.MaterialEditingLibrary.update_material_instance(mi)
    unreal.EditorAssetLibrary.save_loaded_asset(mi, only_if_is_dirty=False)
    return mi


def build_showcase_materials(tex_landscape, tex_checker, tex_sky):
    mel = unreal.MaterialEditingLibrary

    # 1. Master Emissive Material (EmissiveColor * EmissiveStrength -> Emissive; compatible with BrickGI CPU & HW voxelize!)
    m_emissive = get_or_create_material("M_Showcase_Emissive")
    n_base = mel.create_material_expression(m_emissive, unreal.MaterialExpressionVectorParameter, -380, -160)
    n_base.set_editor_property("parameter_name", "BaseColor")
    n_base.set_editor_property("default_value", unreal.LinearColor(0.1, 0.1, 0.1, 1.0))

    n_rough = mel.create_material_expression(m_emissive, unreal.MaterialExpressionScalarParameter, -380, 0)
    n_rough.set_editor_property("parameter_name", "Roughness")
    n_rough.set_editor_property("default_value", 0.35)

    n_ec = mel.create_material_expression(m_emissive, unreal.MaterialExpressionVectorParameter, -480, 140)
    n_ec.set_editor_property("parameter_name", "EmissiveColor")
    n_ec.set_editor_property("default_value", unreal.LinearColor(1.0, 0.5, 0.2, 1.0))

    n_es = mel.create_material_expression(m_emissive, unreal.MaterialExpressionScalarParameter, -480, 320)
    n_es.set_editor_property("parameter_name", "EmissiveStrength")
    n_es.set_editor_property("default_value", 14.0)

    n_mul = mel.create_material_expression(m_emissive, unreal.MaterialExpressionMultiply, -200, 200)
    mel.connect_material_expressions(n_ec, "", n_mul, "A")
    mel.connect_material_expressions(n_es, "", n_mul, "B")

    mel.connect_material_property(n_base, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(n_rough, "", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(n_mul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m_emissive)
    unreal.EditorAssetLibrary.save_loaded_asset(m_emissive, only_if_is_dirty=False)

    # 2. Textured Emissive Display Screen Material (Mountain Landscape Area Light)
    m_screen = get_or_create_material("M_Showcase_EmissiveScreen")
    m_screen.set_editor_property("two_sided", True)

    n_stex = mel.create_material_expression(m_screen, unreal.MaterialExpressionTextureSampleParameter2D, -480, 0)
    n_stex.set_editor_property("parameter_name", "EmissiveTexture")
    n_stex.set_editor_property("texture", tex_landscape)

    n_sstr = mel.create_material_expression(m_screen, unreal.MaterialExpressionScalarParameter, -480, 240)
    n_sstr.set_editor_property("parameter_name", "EmissiveStrength")
    n_sstr.set_editor_property("default_value", 9.0)

    # Expose EmissiveColor vector parameter too so CPU voxelizer fallback also receives colored emission
    n_scol = mel.create_material_expression(m_screen, unreal.MaterialExpressionVectorParameter, -480, 380)
    n_scol.set_editor_property("parameter_name", "EmissiveColor")
    n_scol.set_editor_property("default_value", unreal.LinearColor(1.0, 1.0, 1.0, 1.0))

    n_smul1 = mel.create_material_expression(m_screen, unreal.MaterialExpressionMultiply, -240, 80)
    mel.connect_material_expressions(n_stex, "", n_smul1, "A")
    mel.connect_material_expressions(n_scol, "", n_smul1, "B")

    n_smul2 = mel.create_material_expression(m_screen, unreal.MaterialExpressionMultiply, -90, 120)
    mel.connect_material_expressions(n_smul1, "", n_smul2, "A")
    mel.connect_material_expressions(n_sstr, "", n_smul2, "B")

    n_sblack = mel.create_material_expression(m_screen, unreal.MaterialExpressionConstant3Vector, -240, -140)
    n_sblack.set_editor_property("constant", unreal.LinearColor(0.02, 0.02, 0.02, 1.0))

    mel.connect_material_property(n_sblack, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(n_smul2, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m_screen)
    unreal.EditorAssetLibrary.save_loaded_asset(m_screen, only_if_is_dirty=False)

    # 3. Master PBR Material (Jade, Chrome, Gold, Rough Mirror)
    m_pbr = get_or_create_material("M_Showcase_PBR")
    m_pbr.set_editor_property("two_sided", True)

    p_base = mel.create_material_expression(m_pbr, unreal.MaterialExpressionVectorParameter, -420, -220)
    p_base.set_editor_property("parameter_name", "BaseColor")
    p_base.set_editor_property("default_value", unreal.LinearColor(0.8, 0.8, 0.8, 1.0))

    p_met = mel.create_material_expression(m_pbr, unreal.MaterialExpressionScalarParameter, -420, -40)
    p_met.set_editor_property("parameter_name", "Metallic")
    p_met.set_editor_property("default_value", 0.0)

    p_rgh = mel.create_material_expression(m_pbr, unreal.MaterialExpressionScalarParameter, -420, 60)
    p_rgh.set_editor_property("parameter_name", "Roughness")
    p_rgh.set_editor_property("default_value", 0.2)

    p_ec = mel.create_material_expression(m_pbr, unreal.MaterialExpressionVectorParameter, -420, 180)
    p_ec.set_editor_property("parameter_name", "EmissiveColor")
    p_ec.set_editor_property("default_value", unreal.LinearColor(0.0, 0.0, 0.0, 1.0))

    p_es = mel.create_material_expression(m_pbr, unreal.MaterialExpressionScalarParameter, -420, 340)
    p_es.set_editor_property("parameter_name", "EmissiveStrength")
    p_es.set_editor_property("default_value", 0.0)

    p_emul = mel.create_material_expression(m_pbr, unreal.MaterialExpressionMultiply, -180, 220)
    mel.connect_material_expressions(p_ec, "", p_emul, "A")
    mel.connect_material_expressions(p_es, "", p_emul, "B")

    mel.connect_material_property(p_base, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(p_met, "", unreal.MaterialProperty.MP_METALLIC)
    mel.connect_material_property(p_rgh, "", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(p_emul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m_pbr)
    unreal.EditorAssetLibrary.save_loaded_asset(m_pbr, only_if_is_dirty=False)

    # 4. Reflective Checkerboard Floor Material
    m_checker = get_or_create_material("M_Showcase_CheckerFloor")
    c_uv = mel.create_material_expression(m_checker, unreal.MaterialExpressionTextureCoordinate, -520, -40)
    c_uv.set_editor_property("u_tiling", 8.0)
    c_uv.set_editor_property("v_tiling", 8.0)

    c_tex = mel.create_material_expression(m_checker, unreal.MaterialExpressionTextureSample, -300, -40)
    c_tex.set_editor_property("texture", tex_checker)
    mel.connect_material_expressions(c_uv, "", c_tex, "UVs")

    c_rgh = mel.create_material_expression(m_checker, unreal.MaterialExpressionConstant, -300, 160)
    c_rgh.set_editor_property("r", 0.08)

    c_met = mel.create_material_expression(m_checker, unreal.MaterialExpressionConstant, -300, 240)
    c_met.set_editor_property("r", 0.05)

    mel.connect_material_property(c_tex, "", unreal.MaterialProperty.MP_BASE_COLOR)
    mel.connect_material_property(c_rgh, "", unreal.MaterialProperty.MP_ROUGHNESS)
    mel.connect_material_property(c_met, "", unreal.MaterialProperty.MP_METALLIC)
    mel.recompile_material(m_checker)
    unreal.EditorAssetLibrary.save_loaded_asset(m_checker, only_if_is_dirty=False)

    # 5. Pre-rendered Mobile-Friendly Sky Dome Material (Unlit, TwoSided, works on Mobile ES3_1 & Mac Metal)
    m_sky = get_or_create_material("M_Showcase_SkyDome")
    m_sky.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    m_sky.set_editor_property("two_sided", True)

    s_tex = mel.create_material_expression(m_sky, unreal.MaterialExpressionTextureSampleParameter2D, -420, -40)
    s_tex.set_editor_property("parameter_name", "SkyTexture")
    s_tex.set_editor_property("texture", tex_sky)

    s_bright = mel.create_material_expression(m_sky, unreal.MaterialExpressionScalarParameter, -420, 180)
    s_bright.set_editor_property("parameter_name", "SkyBrightness")
    s_bright.set_editor_property("default_value", 1.35)

    s_mul = mel.create_material_expression(m_sky, unreal.MaterialExpressionMultiply, -180, 40)
    mel.connect_material_expressions(s_tex, "", s_mul, "A")
    mel.connect_material_expressions(s_bright, "", s_mul, "B")

    mel.connect_material_property(s_mul, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    mel.recompile_material(m_sky)
    unreal.EditorAssetLibrary.save_loaded_asset(m_sky, only_if_is_dirty=False)

    # Material Instances
    mats = {
        "emissive_orange": create_or_update_mi(
            "MI_Emissive_Orange",
            m_emissive,
            vec_params={
                "BaseColor": unreal.LinearColor(1.0, 0.55, 0.25, 1.0),
                "EmissiveColor": unreal.LinearColor(1.0, 0.42, 0.14, 1.0),
            },
            scalar_params={"EmissiveStrength": 18.0, "Roughness": 0.35},
        ),
        "emissive_blue": create_or_update_mi(
            "MI_Emissive_Blue",
            m_emissive,
            vec_params={
                "BaseColor": unreal.LinearColor(0.35, 0.55, 1.0, 1.0),
                "EmissiveColor": unreal.LinearColor(0.24, 0.44, 1.0, 1.0),
            },
            scalar_params={"EmissiveStrength": 20.0, "Roughness": 0.25},
        ),
        "emissive_cyan": create_or_update_mi(
            "MI_Emissive_Cyan",
            m_emissive,
            vec_params={
                "BaseColor": unreal.LinearColor(0.30, 0.95, 0.92, 1.0),
                "EmissiveColor": unreal.LinearColor(0.18, 0.96, 0.92, 1.0),
            },
            scalar_params={"EmissiveStrength": 15.0, "Roughness": 0.25},
        ),
        "emissive_mint": create_or_update_mi(
            "MI_Emissive_Mint",
            m_emissive,
            vec_params={
                "BaseColor": unreal.LinearColor(0.35, 1.0, 0.65, 1.0),
                "EmissiveColor": unreal.LinearColor(0.20, 1.0, 0.52, 1.0),
            },
            scalar_params={"EmissiveStrength": 18.0, "Roughness": 0.25},
        ),
        "emissive_red": create_or_update_mi(
            "MI_Emissive_Red",
            m_emissive,
            vec_params={
                "BaseColor": unreal.LinearColor(1.0, 0.20, 0.15, 1.0),
                "EmissiveColor": unreal.LinearColor(1.0, 0.12, 0.08, 1.0),
            },
            scalar_params={"EmissiveStrength": 24.0, "Roughness": 0.30},
        ),
        "emissive_screen": create_or_update_mi(
            "MI_Emissive_LandscapeScreen",
            m_screen,
            vec_params={"EmissiveColor": unreal.LinearColor(1.0, 1.0, 1.0, 1.0)},
            scalar_params={"EmissiveStrength": 8.5},
            tex_params={"EmissiveTexture": tex_landscape},
        ),
        "jade_dragon": create_or_update_mi(
            "MI_Jade_Dragon",
            m_pbr,
            vec_params={
                "BaseColor": unreal.LinearColor(0.08, 0.68, 0.50, 1.0),
                "EmissiveColor": unreal.LinearColor(0.05, 0.42, 0.32, 1.0),
            },
            scalar_params={"Metallic": 0.05, "Roughness": 0.12, "EmissiveStrength": 0.55},
        ),
        "chrome_sphere": create_or_update_mi(
            "MI_Chrome_Sphere",
            m_pbr,
            vec_params={"BaseColor": unreal.LinearColor(0.94, 0.95, 0.97, 1.0)},
            scalar_params={"Metallic": 1.0, "Roughness": 0.04, "EmissiveStrength": 0.0},
        ),
        "gold_buddha": create_or_update_mi(
            "MI_Gold_Buddha",
            m_pbr,
            vec_params={"BaseColor": unreal.LinearColor(1.0, 0.78, 0.22, 1.0)},
            scalar_params={"Metallic": 1.0, "Roughness": 0.12, "EmissiveStrength": 0.0},
        ),
        "rough_mirror": create_or_update_mi(
            "MI_RoughMirror",
            m_pbr,
            vec_params={"BaseColor": unreal.LinearColor(0.86, 0.87, 0.90, 1.0)},
            scalar_params={"Metallic": 0.95, "Roughness": 0.20, "EmissiveStrength": 0.0},
        ),
        "checker_floor": m_checker,
        "sky_dome": m_sky,
        "pedestal": create_or_update_mi(
            "MI_Pedestal_DarkStone",
            m_pbr,
            vec_params={"BaseColor": unreal.LinearColor(0.28, 0.12, 0.12, 1.0)},
            scalar_params={"Metallic": 0.15, "Roughness": 0.35, "EmissiveStrength": 0.0},
        ),
    }
    return mats


def detect_sponza_long_axis_is_x(actor_sub):
    min_p = [1e30, 1e30, 1e30]
    max_p = [-1e30, -1e30, -1e30]
    found = False
    for a in actor_sub.get_all_level_actors():
        if isinstance(a, unreal.StaticMeshActor) and unreal.Name("SponzaGeometry") in a.tags:
            origin, extent = a.get_actor_bounds(False)
            min_p = [min(min_p[0], origin.x - extent.x), min(min_p[1], origin.y - extent.y), min(min_p[2], origin.z - extent.z)]
            max_p = [max(max_p[0], origin.x + extent.x), max(max_p[1], origin.y + extent.y), max(max_p[2], origin.z + extent.z)]
            found = True
    if not found:
        return True
    sx = max_p[0] - min_p[0]
    sy = max_p[1] - min_p[1]
    unreal.log(f"[Showcase] Detected Sponza bounds size X={sx:.1f}, Y={sy:.1f} -> long_axis={'X' if sx >= sy else 'Y'}")
    return sx >= sy


def populate_sponza_showcase(meshes, mats):
    level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    if not unreal.EditorAssetLibrary.does_asset_exist(MAP_PATH):
        raise RuntimeError(f"Sponza map not found at {MAP_PATH}")

    level_sub.load_level(MAP_PATH)

    # Clean previous showcase-generated actors for idempotent re-runs
    removed = 0
    for a in list(actor_sub.get_all_level_actors()):
        if unreal.Name("ShowcaseGenerated") in a.tags:
            actor_sub.destroy_actor(a)
            removed += 1
    if removed:
        unreal.log(f"[Showcase] Cleaned {removed} previous showcase actors.")

    x_is_long = detect_sponza_long_axis_is_x(actor_sub)

    # Coordinate helper: write layouts in canonical Sponza frame (L = long corridor axis, W = cross width, Z = up)
    # and map to world (X, Y, Z) automatically whether Sponza long axis is X or Y!
    def to_world_pos(l_cm, w_cm, z_cm):
        if x_is_long:
            return unreal.Vector(l_cm, w_cm, z_cm)
        return unreal.Vector(-w_cm, l_cm, z_cm)

    def to_world_rot(pitch_deg, yaw_deg, roll_deg=0.0):
        # Note: unreal.Rotator(roll, pitch, yaw) in UE Python!
        final_yaw = yaw_deg if x_is_long else (yaw_deg + 90.0)
        return unreal.Rotator(roll_deg, pitch_deg, final_yaw)

    def spawn_mesh(label, folder, case_tag, sm, mat, l_cm, w_cm, z_cm, rot_pyr=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0), hidden_default=True):
        actor = actor_sub.spawn_actor_from_class(
            unreal.StaticMeshActor,
            to_world_pos(l_cm, w_cm, z_cm),
            to_world_rot(rot_pyr[0], rot_pyr[1], rot_pyr[2]),
        )
        actor.set_actor_label(label)
        actor.set_folder_path(folder)
        actor.tags = [unreal.Name(case_tag), unreal.Name("ShowcaseGenerated")]
        actor.set_actor_hidden_in_game(hidden_default)

        smc = actor.static_mesh_component
        smc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        smc.set_static_mesh(sm)
        smc.set_world_scale3d(unreal.Vector(scale[0], scale[1], scale[2]))
        smc.set_editor_property("cast_shadow", True)
        if mat:
            num_mats = max(1, sm.get_num_sections(0))
            for i in range(num_mats):
                smc.set_material(i, mat)
        return actor

    def spawn_cam_lookat(label, cam_tag, cam_lwz, target_lwz, fov=76.0):
        cam_pos = to_world_pos(*cam_lwz)
        tgt_pos = to_world_pos(*target_lwz)
        look_rot = unreal.MathLibrary.find_look_at_rotation(cam_pos, tgt_pos)
        look_rot.roll = 0.0
        cam = actor_sub.spawn_actor_from_class(unreal.CameraActor, cam_pos, look_rot)
        cam.set_actor_label(label)
        cam.set_folder_path("Cameras")
        cam.tags = [unreal.Name(cam_tag), unreal.Name("ShowcaseGenerated")]
        cc = cam.camera_component
        cc.set_editor_property("constrain_aspect_ratio", False)
        cc.set_editor_property("field_of_view", fov)
        return cam

    def spawn_point_light(label, folder, case_tag, l_cm, w_cm, z_cm, color, intensity_cd, radius_cm):
        pl = actor_sub.spawn_actor_from_class(
            unreal.PointLight,
            to_world_pos(l_cm, w_cm, z_cm),
            unreal.Rotator(0.0, 0.0, 0.0),
        )
        pl.set_actor_label(label)
        pl.set_folder_path(folder)
        pl.tags = [unreal.Name(case_tag), unreal.Name("ShowcaseGenerated")]
        pl.set_actor_hidden_in_game(True)
        lc = pl.light_component
        lc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        lc.set_editor_property("intensity_units", unreal.LightUnits.CANDELAS)
        lc.set_intensity(intensity_cd)
        lc.set_light_color(color)
        lc.set_editor_property("attenuation_radius", radius_cm)
        lc.set_editor_property("cast_shadows", True)
        return pl

    plane_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Plane.Plane")
    sphere_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Sphere.Sphere")
    cyl_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Cylinder.Cylinder")
    cube_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Cube.Cube")

    # =========================================================================
    # Pre-rendered Mobile-Friendly Sky Dome (Unlit, radius=300m > 200m so BrickGI skips voxelizing it)
    # =========================================================================
    sky_dome = actor_sub.spawn_actor_from_class(
        unreal.StaticMeshActor,
        unreal.Vector(0.0, 0.0, 0.0),
        unreal.Rotator(0.0, 0.0, 0.0),
    )
    sky_dome.set_actor_label("Sponza_SkyDome")
    sky_dome.set_folder_path("Lighting")
    sky_dome.tags = [unreal.Name("ShowcaseSkyDome"), unreal.Name("ShowcaseGenerated")]
    sky_dome.set_actor_hidden_in_game(False)
    sky_dome.set_actor_enable_collision(False)
    sd_smc = sky_dome.static_mesh_component
    sd_smc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sd_smc.set_static_mesh(sphere_mesh)
    sd_smc.set_world_scale3d(unreal.Vector(600.0, 600.0, 600.0))
    sd_smc.set_editor_property("cast_shadow", False)
    sd_smc.set_collision_enabled(unreal.CollisionEnabled.NO_COLLISION)
    sd_smc.set_material(0, mats["sky_dome"])

    # =========================================================================
    # CASE 1: Emissive Materials (Ref 1: Dark Sponza lit by 5 glowing colored meshes)
    # =========================================================================
    f1 = "Showcase/Case_EmissiveMaterials"
    t1 = "Case_EmissiveMaterials"
    # Orange Stanford Bunny floating mid-left
    spawn_mesh("Emissive_Bunny_Orange", f1, t1, meshes["bunny"], mats["emissive_orange"],
               l_cm=220.0, w_cm=-160.0, z_cm=260.0, rot_pyr=(0.0, -140.0, 0.0), scale=(1.55, 1.55, 1.55))
    # Blue Torus standing in the far archway
    spawn_mesh("Emissive_Torus_Blue", f1, t1, meshes["torus"], mats["emissive_blue"],
               l_cm=620.0, w_cm=-40.0, z_cm=90.0, rot_pyr=(0.0, 90.0, 0.0), scale=(1.75, 1.75, 1.75))
    # Cyan Stanford Dragon on the atrium floor foreground
    spawn_mesh("Emissive_Dragon_Cyan", f1, t1, meshes["dragon"], mats["emissive_cyan"],
               l_cm=-140.0, w_cm=-20.0, z_cm=0.0, rot_pyr=(0.0, -120.0, 0.0), scale=(1.55, 1.55, 1.55))
    # Mint-Green Utah Teapot on the right upper gallery
    spawn_mesh("Emissive_Teapot_Mint", f1, t1, meshes["teapot"], mats["emissive_mint"],
               l_cm=-260.0, w_cm=340.0, z_cm=455.0, rot_pyr=(0.0, -45.0, 0.0), scale=(1.15, 1.15, 1.15))
    # Red Emissive Upper-Gallery Sphere further down the right corridor
    spawn_mesh("Emissive_RedGalleryOrb", f1, t1, sphere_mesh, mats["emissive_red"],
               l_cm=260.0, w_cm=360.0, z_cm=590.0, rot_pyr=(0.0, 0.0, 0.0), scale=(1.45, 1.45, 1.45))

    spawn_cam_lookat("Cam_Case_EmissiveMaterials", "Cam_Case_EmissiveMaterials",
                     cam_lwz=(-650.0, 155.0, 510.0), target_lwz=(40.0, 10.0, 195.0), fov=78.0)

    # =========================================================================
    # CASE 2: Emissive Area Light (Ref 2: Giant Glowing Mountain Landscape Screen)
    # =========================================================================
    f2 = "Showcase/Case_AreaLight"
    t2 = "Case_AreaLight"
    # Giant vertical glowing landscape display (UE Plane is 100x100 in XY; Pitch=0, Yaw=90, Roll=90 stands it upright facing -L with sky on top!)
    spawn_mesh("AreaLight_LandscapeScreen", f2, t2, plane_mesh, mats["emissive_screen"],
               l_cm=160.0, w_cm=0.0, z_cm=270.0, rot_pyr=(0.0, 90.0, 90.0), scale=(5.2, 3.25, 1.0))
    # Low circular pedestal beneath screen
    spawn_mesh("AreaLight_Pedestal", f2, t2, cyl_mesh, mats["pedestal"],
               l_cm=160.0, w_cm=0.0, z_cm=16.0, rot_pyr=(0.0, 0.0, 0.0), scale=(2.8, 2.8, 0.32))
    # Glossy checkerboard floor strip in front of display to catch rich reflections & colored GI
    spawn_mesh("AreaLight_CheckerFloor", f2, t2, plane_mesh, mats["checker_floor"],
               l_cm=-240.0, w_cm=0.0, z_cm=2.5, rot_pyr=(0.0, 0.0, 0.0), scale=(10.5, 7.2, 1.0))

    spawn_cam_lookat("Cam_Case_AreaLight", "Cam_Case_AreaLight",
                     cam_lwz=(-620.0, 0.0, 215.0), target_lwz=(160.0, 0.0, 240.0), fov=74.0)

    # =========================================================================
    # CASE 3: Teaser 1 — Giant Jade Dragon Showcase (Ref 3)
    # =========================================================================
    f3 = "Showcase/Case_TeaserDragon"
    t3 = "Case_TeaserDragon"
    spawn_mesh("Teaser_JadeDragon_Hero", f3, t3, meshes["dragon"], mats["jade_dragon"],
               l_cm=-60.0, w_cm=0.0, z_cm=0.0, rot_pyr=(0.0, -145.0, 0.0), scale=(3.2, 3.2, 3.2))

    # Inside open central atrium (|W| = 135 < 230) so upper-gallery columns never obstruct the Jade Dragon
    spawn_cam_lookat("Cam_Case_TeaserDragon", "Cam_Case_TeaserDragon",
                     cam_lwz=(-560.0, 135.0, 430.0), target_lwz=(-40.0, 0.0, 135.0), fov=72.0)

    # =========================================================================
    # CASE 4: Teaser 2 — Material Trio Showcase (Ref 4: Chrome + Jade Dragon + Gold Buddha + Rough Mirror)
    # =========================================================================
    f4 = "Showcase/Case_TeaserTrio"
    t4 = "Case_TeaserTrio"
    # Reflective checkerboard floor
    spawn_mesh("Trio_CheckerFloor", f4, t4, plane_mesh, mats["checker_floor"],
               l_cm=-80.0, w_cm=0.0, z_cm=2.5, rot_pyr=(0.0, 0.0, 0.0), scale=(11.0, 7.2, 1.0))
    # Floating Chrome Mirror Sphere (left foreground)
    spawn_mesh("Trio_ChromeSphere", f4, t4, sphere_mesh, mats["chrome_sphere"],
               l_cm=-160.0, w_cm=-175.0, z_cm=175.0, rot_pyr=(0.0, 0.0, 0.0), scale=(2.05, 2.05, 2.05))
    # Jade Stanford Dragon (center floor)
    spawn_mesh("Trio_JadeDragon", f4, t4, meshes["dragon"], mats["jade_dragon"],
               l_cm=-20.0, w_cm=15.0, z_cm=0.0, rot_pyr=(0.0, -155.0, 0.0), scale=(1.75, 1.75, 1.75))
    # Gold Happy Buddha (right foreground)
    spawn_mesh("Trio_GoldBuddha", f4, t4, meshes["buddha"], mats["gold_buddha"],
               l_cm=-220.0, w_cm=165.0, z_cm=0.0, rot_pyr=(0.0, -155.0, 0.0), scale=(2.95, 2.95, 2.95))
    # Vertical Rough Mirror backdrop panel behind the dragon
    spawn_mesh("Trio_RoughMirrorPanel", f4, t4, cube_mesh, mats["rough_mirror"],
               l_cm=180.0, w_cm=85.0, z_cm=210.0, rot_pyr=(0.0, -24.0, 0.0), scale=(0.08, 2.6, 2.8))
    # Subtle warm fill PointLight to make chrome/gold speculars & GI bounce read cleanly
    spawn_point_light("Trio_WarmFillLight", f4, t4,
                      l_cm=-320.0, w_cm=-40.0, z_cm=340.0,
                      color=unreal.LinearColor(1.0, 0.94, 0.85, 1.0), intensity_cd=18.0, radius_cm=1200.0)

    spawn_cam_lookat("Cam_Case_TeaserTrio", "Cam_Case_TeaserTrio",
                     cam_lwz=(-560.0, -15.0, 175.0), target_lwz=(-60.0, 0.0, 145.0), fov=72.0)

    level_sub.save_current_level()
    unreal.log(f"[Showcase] Successfully populated and saved {MAP_PATH} with all 5 switchable test cases!")


def main():
    meshes = {
        "bunny": import_static_mesh(os.path.join(NORM_DIR, "SM_StanfordBunny.obj"), DEST_MESH_PATH, "SM_StanfordBunny"),
        "dragon": import_static_mesh(os.path.join(NORM_DIR, "SM_StanfordDragon.obj"), DEST_MESH_PATH, "SM_StanfordDragon"),
        "teapot": import_static_mesh(os.path.join(NORM_DIR, "SM_UtahTeapot.obj"), DEST_MESH_PATH, "SM_UtahTeapot"),
        "buddha": import_static_mesh(os.path.join(NORM_DIR, "SM_HappyBuddha.obj"), DEST_MESH_PATH, "SM_HappyBuddha"),
        "torus": import_static_mesh(os.path.join(NORM_DIR, "SM_ShowcaseTorus.obj"), DEST_MESH_PATH, "SM_ShowcaseTorus"),
    }
    tex_landscape = import_texture(os.path.join(RAW_DIR, "emissive_landscape.png"), DEST_TEX_PATH, "T_EmissiveLandscape")
    tex_checker = import_texture(os.path.join(RAW_DIR, "checkerboard_floor.png"), DEST_TEX_PATH, "T_CheckerboardFloor")
    tex_sky = import_texture(os.path.join(RAW_DIR, "sky_daylight.png"), DEST_TEX_PATH, "T_Sky_Daylight")

    mats = build_showcase_materials(tex_landscape, tex_checker, tex_sky)
    populate_sponza_showcase(meshes, mats)
    unreal.log("=== SPONZA_SHOWCASE_SETUP_COMPLETE ===")


if __name__ == "__main__":
    main()
