"""Import Crytek Sponza (VCTRenderer / Khronos glTF classic version) into UE 5.8
and build the persistent GI benchmark map /Game/Maps/L_Sponza_BrickGI.

Run via:
  UnrealEditor-Cmd.exe BrickGIProject.uproject -DisablePlugins=NNEDenoiser -unattended -nop4 -nosplash \
    -ExecutePythonScript="f:/Workspace/GeminiTest/BrickGIProject/Scripts/import_sponza_and_build_map.py"
"""
import os
import unreal


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLTF_PATH = os.path.join(REPO_ROOT, "RawAssets", "glTF-Sample-Assets", "Models", "Sponza", "glTF", "Sponza.gltf")
DEST_CONTENT_PATH = "/Game/Sponza"
MAP_PATH = "/Game/Maps/L_Sponza_BrickGI"


def import_sponza_gltf():
    if not os.path.exists(GLTF_PATH):
        raise RuntimeError(f"Sponza glTF not found at {GLTF_PATH}")

    # Check if already imported
    existing = unreal.EditorAssetLibrary.list_assets(DEST_CONTENT_PATH, recursive=True)
    meshes = [a for a in existing if isinstance(unreal.EditorAssetLibrary.load_asset(a), unreal.StaticMesh)]
    if meshes:
        unreal.log(f"[SponzaImport] Found existing {len(meshes)} StaticMesh(es) under {DEST_CONTENT_PATH}, reusing.")
        return meshes

    unreal.log(f"[SponzaImport] Importing {GLTF_PATH} -> {DEST_CONTENT_PATH} ...")
    task = unreal.AssetImportTask()
    task.filename = GLTF_PATH
    task.destination_path = DEST_CONTENT_PATH
    task.automated = True
    task.save = True
    task.replace_existing = True
    task.replace_existing_settings = True

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    asset_tools.import_asset_tasks([task])

    imported = unreal.EditorAssetLibrary.list_assets(DEST_CONTENT_PATH, recursive=True)
    unreal.log(f"[SponzaImport] Total assets under {DEST_CONTENT_PATH}: {len(imported)}")
    meshes = []
    for asset_path in imported:
        obj = unreal.EditorAssetLibrary.load_asset(asset_path)
        if isinstance(obj, unreal.StaticMesh):
            meshes.append(asset_path)
    unreal.log(f"[SponzaImport] Imported StaticMeshes ({len(meshes)}): {meshes[:10]}")
    return meshes


def configure_sponza_meshes(mesh_paths):
    loaded_meshes = []
    combined_min = [1e30, 1e30, 1e30]
    combined_max = [-1e30, -1e30, -1e30]

    for mp in mesh_paths:
        sm = unreal.EditorAssetLibrary.load_asset(mp)
        if not isinstance(sm, unreal.StaticMesh):
            continue
        # Ensure CPU access is enabled so BrickGISubsystem can voxelize cleanly in both Editor and -game!
        try:
            sm.set_editor_property("allow_cpu_access", True)
        except Exception as e:
            unreal.log_warning(f"[SponzaImport] allow_cpu_access warning on {mp}: {e}")

        # Disable Nanite if enabled so standard LOD0 + ES3_1 mobile deferred work cleanly
        try:
            nanite_settings = sm.get_editor_property("nanite_settings")
            if nanite_settings.get_editor_property("enabled"):
                nanite_settings.set_editor_property("enabled", False)
                sm.set_editor_property("nanite_settings", nanite_settings)
        except Exception:
            pass

        unreal.EditorAssetLibrary.save_loaded_asset(sm, only_if_is_dirty=False)
        bounds = sm.get_bounding_box()
        bmin = bounds.min
        bmax = bounds.max
        combined_min = [min(combined_min[0], bmin.x), min(combined_min[1], bmin.y), min(combined_min[2], bmin.z)]
        combined_max = [max(combined_max[0], bmax.x), max(combined_max[1], bmax.y), max(combined_max[2], bmax.z)]
        unreal.log(
            f"[SponzaImport] Mesh {mp}: mats={sm.get_num_sections(0)} "
            f"bounds=({bmin.x:.1f},{bmin.y:.1f},{bmin.z:.1f})..({bmax.x:.1f},{bmax.y:.1f},{bmax.z:.1f})"
        )

        # Normalize legacy Crytek MTL Kd=0.588 BaseColorFactor -> 1.0 on all 25 glTF PBR material instances
        # so BaseColorTexture carries true PBR albedo (fixes double-darkened stone & muted curtains!)
        mats = sm.get_editor_property("static_materials")
        fixed_mats = 0
        for idx, smat in enumerate(mats):
            mi = smat.material_interface
            if isinstance(mi, unreal.MaterialInstanceConstant):
                try:
                    unreal.MaterialEditingLibrary.set_material_instance_vector_parameter_value(
                        mi, "BaseColorFactor", unreal.LinearColor(1.0, 1.0, 1.0, 1.0)
                    )
                    unreal.MaterialEditingLibrary.update_material_instance(mi)
                    unreal.EditorAssetLibrary.save_loaded_asset(mi, only_if_is_dirty=False)
                    fixed_mats += 1
                except Exception:
                    pass
        unreal.log(f"[SponzaImport] Normalized BaseColorFactor=1.0 on {fixed_mats}/{len(mats)} Sponza PBR materials.")

        loaded_meshes.append(sm)

    return loaded_meshes, combined_min, combined_max


def build_sponza_level(meshes, bmin, bmax):
    level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    if unreal.EditorAssetLibrary.does_asset_exist(MAP_PATH):
        level_sub.load_level(MAP_PATH)
        for existing in actor_sub.get_all_level_actors():
            if isinstance(
                existing,
                (
                    unreal.StaticMeshActor,
                    unreal.Light,
                    unreal.CameraActor,
                    unreal.PlayerStart,
                    unreal.PostProcessVolume,
                ),
            ):
                actor_sub.destroy_actor(existing)
    else:
        if not level_sub.new_level(MAP_PATH):
            raise RuntimeError(f"Failed to create level {MAP_PATH}")

    size = [bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2]]
    center = [(bmin[0] + bmax[0]) * 0.5, (bmin[1] + bmax[1]) * 0.5, (bmin[2] + bmax[2]) * 0.5]
    unreal.log(f"[SponzaImport] Combined Bounds Min={bmin} Max={bmax} Size={size} Center={center}")

    # Normalize scale so long axis is ~2950 cm (classic ~29.5 m Crytek Sponza), and center XY at (0,0) with floor at Z=0
    long_axis = max(size[0], size[1])
    scale = 1.0
    if long_axis > 1.0 and (long_axis < 1500.0 or long_axis > 6000.0):
        scale = 2950.0 / long_axis
        unreal.log(f"[SponzaImport] Rescaling Sponza by {scale:.4f} (long_axis was {long_axis:.1f} cm)")

    offset = unreal.Vector(-center[0] * scale, -center[1] * scale, -bmin[2] * scale)
    scaled_size = [size[0] * scale, size[1] * scale, size[2] * scale]
    unreal.log(f"[SponzaImport] Spawn Offset={offset}, Final Size={scaled_size}")

    for idx, sm in enumerate(meshes):
        actor = actor_sub.spawn_actor_from_class(unreal.StaticMeshActor, offset, unreal.Rotator(0.0, 0.0, 0.0))
        actor.set_actor_label(f"Sponza_{sm.get_name()}")
        actor.set_folder_path("Sponza")
        tags = list(actor.tags)
        tags.append(unreal.Name("SponzaGeometry"))
        actor.tags = tags

        smc = actor.static_mesh_component
        smc.set_editor_property("mobility", unreal.ComponentMobility.STATIC)
        smc.set_static_mesh(sm)
        smc.set_world_scale3d(unreal.Vector(scale, scale, scale))
        smc.set_editor_property("cast_shadow", True)

    # Determine which horizontal axis is the long corridor axis (X vs Y)
    x_is_long = scaled_size[0] >= scaled_size[1]
    unreal.log(f"[SponzaImport] Long axis is {'X' if x_is_long else 'Y'} (SizeX={scaled_size[0]:.1f}, SizeY={scaled_size[1]:.1f}, SizeZ={scaled_size[2]:.1f})")

    # Classic VCTRenderer Sponza Lighting:
    # Steep warm Directional Sun pouring through the open courtyard roof onto arches, floor & hanging curtains,
    # leaving the lower & upper side colonnades in shadow to be illuminated by multi-bounce BrickGI!
    # Note: DefaultEngine.ini already disables AutoExposure (EV=0), so no AEM_MANUAL PostProcessVolume is needed.
    sun_yaw = -26.0 if x_is_long else 64.0
    sun = actor_sub.spawn_actor_from_class(
        unreal.DirectionalLight,
        unreal.Vector(0.0, 0.0, 1600.0),
        unreal.Rotator(0.0, -64.0, sun_yaw),  # (Roll, Pitch, Yaw)
    )
    sun.set_actor_label("Sponza_SunLight")
    sun.set_folder_path("Lighting")
    sc = sun.light_component
    sc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sc.set_intensity(12.0)
    sc.set_light_color(unreal.LinearColor(1.0, 0.94, 0.84, 1.0))
    sc.set_editor_property("cast_shadows", True)
    sc.set_editor_property("dynamic_shadow_distance_movable_light", 10000.0)
    sc.set_editor_property("dynamic_shadow_cascades", 4)

    sky = actor_sub.spawn_actor_from_class(unreal.SkyLight, unreal.Vector(0.0, 0.0, 1800.0), unreal.Rotator(0.0, 0.0, 0.0))
    sky.set_actor_label("Sponza_SkyLight")
    sky.set_folder_path("Lighting")
    sky_c = sky.light_component
    sky_c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sky_c.set_intensity(0.08)
    sky_c.set_light_color(unreal.LinearColor(0.55, 0.72, 1.0, 1.0))
    sky_c.set_editor_property("cast_shadows", False)

    # Spawn 4 classic VCTRenderer viewpoints (oriented along the detected long axis)
    def spawn_cam(label, loc, rot, fov=78.0):
        cam = actor_sub.spawn_actor_from_class(
            unreal.CameraActor,
            unreal.Vector(loc[0], loc[1], loc[2]),
            unreal.Rotator(rot[0], rot[1], rot[2]),
        )
        cam.set_actor_label(label)
        cam.set_folder_path("Cameras")
        cc = cam.camera_component
        cc.set_editor_property("constrain_aspect_ratio", False)
        cc.set_editor_property("field_of_view", fov)
        return cam

    if x_is_long:
        spawn_cam("Cam_01_AtriumWide",      (-950.0,   0.0, 220.0), (0.0,  -4.0,   0.0), 78.0)
        spawn_cam("Cam_02_CurtainsBounce",  (-320.0, 120.0, 200.0), (0.0,  -2.0, -35.0), 74.0)
        spawn_cam("Cam_03_ColonnadeShadow", (-520.0, 320.0, 185.0), (0.0,  -2.0, -38.0), 78.0)
        spawn_cam("Cam_04_UpperGallery",    (-720.0, 290.0, 560.0), (0.0, -16.0, -28.0), 78.0)
        ps_loc = (-950.0, 0.0, 180.0)
        ps_rot = (0.0, 0.0, 0.0)
    else:
        spawn_cam("Cam_01_AtriumWide",      (   0.0,-950.0, 220.0), (0.0,  -4.0,  90.0), 78.0)
        spawn_cam("Cam_02_CurtainsBounce",  ( 120.0,-320.0, 200.0), (0.0,  -2.0,  55.0), 74.0)
        spawn_cam("Cam_03_ColonnadeShadow", (-460.0,-700.0, 185.0), (0.0,  -3.0,  68.0), 78.0)
        spawn_cam("Cam_04_UpperGallery",    ( 420.0,-850.0, 620.0), (0.0, -18.0, 114.0), 78.0)
        ps_loc = (0.0, -950.0, 180.0)
        ps_rot = (0.0, 0.0, 90.0)

    ps = actor_sub.spawn_actor_from_class(
        unreal.PlayerStart,
        unreal.Vector(ps_loc[0], ps_loc[1], ps_loc[2]),
        unreal.Rotator(ps_rot[0], ps_rot[1], ps_rot[2]),
    )
    ps.set_actor_label("Sponza_PlayerStart")
    ps.set_folder_path("Cameras")

    level_sub.save_current_level()
    unreal.log(f"[SponzaImport] Successfully saved Sponza level: {MAP_PATH}")


def main():
    mesh_paths = import_sponza_gltf()
    if not mesh_paths:
        raise RuntimeError("No StaticMesh imported from Sponza.gltf!")
    meshes, bmin, bmax = configure_sponza_meshes(mesh_paths)
    build_sponza_level(meshes, bmin, bmax)
    unreal.log("=== SPONZA_IMPORT_AND_LEVEL_BUILD_COMPLETE ===")


if __name__ == "__main__":
    main()
