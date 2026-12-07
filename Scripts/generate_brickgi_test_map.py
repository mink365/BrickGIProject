import unreal

def create_material_instance(name, parent_mat, rgba, roughness=0.92):
    package_path = "/Game/Materials"
    asset_path = f"{package_path}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        mic = unreal.EditorAssetLibrary.load_asset(asset_path)
    else:
        asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
        factory = unreal.MaterialInstanceConstantFactoryNew()
        mic = asset_tools.create_asset(name, package_path, unreal.MaterialInstanceConstant, factory)

    unreal.MaterialEditingLibrary.set_material_instance_parent(mic, parent_mat)
    unreal.MaterialEditingLibrary.set_material_instance_vector_parameter_value(
        mic, "Color", unreal.LinearColor(rgba[0], rgba[1], rgba[2], 1.0)
    )
    unreal.MaterialEditingLibrary.set_material_instance_scalar_parameter_value(
        mic, "Roughness", roughness
    )
    unreal.MaterialEditingLibrary.update_material_instance(mic)
    unreal.EditorAssetLibrary.save_loaded_asset(mic, only_if_is_dirty=False)
    unreal.log(f"[BrickGI MapGen] Saved Material: {asset_path}")
    return mic


def main():
    cube_mesh = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/Cube")
    base_mat = unreal.EditorAssetLibrary.load_asset("/Engine/BasicShapes/BasicShapeMaterial")
    if not cube_mesh or not base_mat:
        raise RuntimeError("Failed to load /Engine/BasicShapes/Cube or BasicShapeMaterial")

    # 1. Create persistent Material Instances under /Game/Materials/
    mats = {
        "white":      create_material_instance("MI_BrickGI_White",       base_mat, (0.84, 0.84, 0.82)),
        "red":        create_material_instance("MI_BrickGI_Red",         base_mat, (0.92, 0.05, 0.04)),
        "green":      create_material_instance("MI_BrickGI_Green",       base_mat, (0.05, 0.86, 0.09)),
        "orange":     create_material_instance("MI_BrickGI_Orange",      base_mat, (0.95, 0.36, 0.03)),
        "blue":       create_material_instance("MI_BrickGI_Blue",        base_mat, (0.12, 0.52, 0.95)),
        "end_blue":   create_material_instance("MI_BrickGI_EndBlue",     base_mat, (0.20, 0.50, 0.88)),
        "sandstone":  create_material_instance("MI_BrickGI_Sandstone",   base_mat, (0.88, 0.68, 0.42)),
        "sundeck":    create_material_instance("MI_BrickGI_SunDeck",     base_mat, (0.92, 0.68, 0.30)),
        "ext_sun":    create_material_instance("MI_BrickGI_ExteriorSun", base_mat, (0.95, 0.35, 0.05)),
        "ground":     create_material_instance("MI_BrickGI_Ground",      base_mat, (0.28, 0.30, 0.32)),
    }

    # 2. Create fresh empty level /Game/Maps/L_BrickGI_Test
    level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    map_path = "/Game/Maps/L_BrickGI_Test"
    if unreal.EditorAssetLibrary.does_asset_exist(map_path):
        level_sub.load_level(map_path)
        for existing in actor_sub.get_all_level_actors():
            if isinstance(existing, (unreal.StaticMeshActor, unreal.Light, unreal.CameraActor, unreal.PlayerStart)):
                actor_sub.destroy_actor(existing)
    else:
        if not level_sub.new_level(map_path):
            raise RuntimeError(f"Failed to create new level {map_path}")

    def spawn_box(label, folder, center, size, mat_key, movable=False):
        actor = actor_sub.spawn_actor_from_class(
            unreal.StaticMeshActor,
            unreal.Vector(center[0], center[1], center[2]),
            unreal.Rotator(0.0, 0.0, 0.0),
        )
        actor.set_actor_label(label)
        actor.set_folder_path(folder)
        tags = list(actor.tags)
        tags.append(unreal.Name(label))
        actor.tags = tags

        smc = actor.static_mesh_component
        smc.set_editor_property(
            "mobility",
            unreal.ComponentMobility.MOVABLE if movable else unreal.ComponentMobility.STATIC,
        )
        smc.set_static_mesh(cube_mesh)
        smc.set_world_scale3d(unreal.Vector(size[0] / 100.0, size[1] / 100.0, size[2] / 100.0))
        smc.set_material(0, mats[mat_key])
        smc.set_editor_property("cast_shadow", True)
        return actor

    def spawn_cam(label, loc, rot, fov=82.0):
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

    # Global Ground (Top at Z = -30cm, strictly below all Z1..Z4 room floors at Z = 0 to prevent Z-fighting!)
    spawn_box("GlobalGround", "Environment", (700, 700, -80), (5000, 5000, 100), "ground")

    # =========================================================================
    # Global Lighting
    # =========================================================================
    sun = actor_sub.spawn_actor_from_class(
        unreal.DirectionalLight,
        unreal.Vector(0, 0, 1000),
        unreal.Rotator(0.0, -48.0, -24.0),  # (Roll, Pitch, Yaw) in unreal.Rotator!
    )
    sun.set_actor_label("Sun_DirectionalLight")
    sun.set_folder_path("Lighting")
    sun_c = sun.light_component
    sun_c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sun_c.set_intensity(4.5)
    sun_c.set_light_color(unreal.LinearColor(1.0, 0.95, 0.86, 1.0))
    sun_c.set_editor_property("cast_shadows", True)
    sun_c.set_editor_property("dynamic_shadow_distance_movable_light", 8000.0)
    sun_c.set_editor_property("dynamic_shadow_cascades", 3)

    sky = actor_sub.spawn_actor_from_class(
        unreal.SkyLight,
        unreal.Vector(0, 0, 1200),
        unreal.Rotator(0.0, 0.0, 0.0),
    )
    sky.set_actor_label("Sky_SkyLight")
    sky.set_folder_path("Lighting")
    sky_c = sky.light_component
    sky_c.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    sky_c.set_intensity(0.05)
    sky_c.set_light_color(unreal.LinearColor(0.55, 0.72, 1.0, 1.0))
    sky_c.set_editor_property("cast_shadows", False)

    # =========================================================================
    # ZONE 1: Cornell Color Bleed Chamber (X=0, Y=0)
    # =========================================================================
    spawn_box("Z1_Floor",      "Zone1_Cornell", (0, 0, -25),      (900, 900, 50),  "white")
    spawn_box("Z1_Ceiling",    "Zone1_Cornell", (250, 0, 475),    (400, 900, 50),  "white")
    spawn_box("Z1_BackWall",   "Zone1_Cornell", (425, 0, 225),    (50, 900, 500),  "white")
    spawn_box("Z1_LeftRed",    "Zone1_Cornell", (0, -425, 225),   (900, 50, 500),  "red")
    spawn_box("Z1_RightGreen", "Zone1_Cornell", (0, 425, 225),    (900, 50, 500),  "green")
    spawn_box("Z1_CubeLeft",   "Zone1_Cornell", (140, -165, 100), (140, 140, 200), "white")
    spawn_box("Z1_CubeRight",  "Zone1_Cornell", (170, 165, 75),   (140, 140, 150), "white")

    for label, yaw in [("Z1_RedWallSpot", -90.0), ("Z1_GreenWallSpot", 90.0)]:
        sp = actor_sub.spawn_actor_from_class(
            unreal.SpotLight,
            unreal.Vector(80, 0, 290),
            unreal.Rotator(0.0, -14.0, yaw),  # (Roll, Pitch, Yaw) - aimed squarely at Red/Green side walls
        )
        sp.set_actor_label(label)
        sp.set_folder_path("Lighting")
        sc = sp.spot_light_component
        sc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
        sc.set_intensity_units(unreal.LightUnits.CANDELAS)
        sc.set_intensity(38.0)
        sc.set_attenuation_radius(720.0)
        sc.set_outer_cone_angle(38.0)
        sc.set_inner_cone_angle(22.0)
        sc.set_light_color(unreal.LinearColor(1.0, 0.98, 0.94, 1.0))
        sc.set_editor_property("cast_shadows", True)

    # =========================================================================
    # ZONE 2: Thin-Wall 0.5m (50cm = 1 Voxel) Anti-Leak Chamber (X=0, Y=1400)
    # =========================================================================
    z2 = (0, 1400, 0)
    spawn_box("Z2_Floor",       "Zone2_ThinWall_0.5m", (z2[0]+0,    z2[1]+0,    -25), (800, 800, 50),  "white")
    spawn_box("Z2_Ceiling",     "Zone2_ThinWall_0.5m", (z2[0]+0,    z2[1]+0,    425), (800, 800, 50),  "white")
    spawn_box("Z2_ThinWall",    "Zone2_ThinWall_0.5m", (z2[0]-325,  z2[1]+0,    200), (50,  800, 500), "white")
    spawn_box("Z2_BackWall",    "Zone2_ThinWall_0.5m", (z2[0]+325,  z2[1]+0,    200), (50,  800, 500), "white")
    spawn_box("Z2_SideWallL",   "Zone2_ThinWall_0.5m", (z2[0]+0,    z2[1]-325,  200), (800, 50,  500), "white")
    spawn_box("Z2_SideWallR",   "Zone2_ThinWall_0.5m", (z2[0]+0,    z2[1]+325,  200), (800, 50,  500), "white")
    spawn_box("Z2_ExteriorSun", "Zone2_ThinWall_0.5m", (z2[0]-525,  z2[1]+0,    25),  (350, 700, 50),  "ext_sun")
    spawn_box("Z2_InnerBox",    "Zone2_ThinWall_0.5m", (z2[0]-80,   z2[1]+100,  75),  (100, 100, 150), "white")

    dim = actor_sub.spawn_actor_from_class(
        unreal.PointLight,
        unreal.Vector(z2[0] + 210, z2[1], 310),
        unreal.Rotator(0.0, 0.0, 0.0),
    )
    dim.set_actor_label("Z2_DarkRoom_DimBulb")
    dim.set_folder_path("Lighting")
    dc = dim.point_light_component
    dc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    dc.set_intensity_units(unreal.LightUnits.CANDELAS)
    dc.set_intensity(1.2)
    dc.set_attenuation_radius(520.0)
    dc.set_light_color(unreal.LinearColor(0.35, 0.58, 1.0, 1.0))
    dc.set_editor_property("cast_shadows", True)

    # =========================================================================
    # ZONE 3: Dynamic Moving Wall & Occluder (X=1400, Y=0)
    # =========================================================================
    z3 = (1400, 0, 0)
    spawn_box("Z3_Floor",            "Zone3_Dynamic", (z3[0]+0,   z3[1]+0,   -25), (800, 800, 50),  "white")
    spawn_box("Z3_Ceiling",          "Zone3_Dynamic", (z3[0]+160, z3[1]+0,   425), (480, 800, 50),  "white")
    spawn_box("Z3_BackWall",         "Zone3_Dynamic", (z3[0]+375, z3[1]+0,   200), (50,  800, 450), "white")
    spawn_box("Z3_SideWallR",        "Zone3_Dynamic", (z3[0]+0,   z3[1]+375, 200), (800, 50,  450), "white")
    spawn_box("Z3_SideWallL",        "Zone3_Dynamic", (z3[0]+0,   z3[1]-375, 200), (800, 50,  450), "white")
    spawn_box("Z3_DynamicColorWall", "Zone3_Dynamic", (z3[0]+60,  z3[1]-240, 170), (280, 50,  320), "orange", movable=True)
    spawn_box("Z3_DynamicOccluder",  "Zone3_Dynamic", (z3[0]+140, z3[1]+140, 125), (120, 120, 250), "blue",   movable=True)

    dyn_l = actor_sub.spawn_actor_from_class(
        unreal.PointLight,
        unreal.Vector(z3[0] - 20, z3[1] - 40, 260),
        unreal.Rotator(0.0, 0.0, 0.0),
    )
    dyn_l.set_actor_label("Z3_DynamicPointLight")
    dyn_l.set_folder_path("Lighting")
    dlc = dyn_l.point_light_component
    dlc.set_editor_property("mobility", unreal.ComponentMobility.MOVABLE)
    dlc.set_intensity_units(unreal.LightUnits.CANDELAS)
    dlc.set_intensity(20.0)
    dlc.set_attenuation_radius(880.0)
    dlc.set_light_color(unreal.LinearColor(1.0, 0.95, 0.85, 1.0))
    dlc.set_editor_property("cast_shadows", True)

    # =========================================================================
    # ZONE 4: Multi-Pillar Corridor (X=1400, Y=1400)
    # =========================================================================
    z4 = (1400, 1400, 0)
    spawn_box("Z4_Floor",     "Zone4_Corridor", (z4[0]+0,   z4[1]+0,    -25), (1200, 550, 50),  "white")
    spawn_box("Z4_Ceiling",   "Zone4_Corridor", (z4[0]+0,   z4[1]+0,    425), (1200, 550, 50),  "white")
    spawn_box("Z4_SolidWall", "Zone4_Corridor", (z4[0]+0,   z4[1]-250,  200), (1200, 50,  450), "sandstone")
    spawn_box("Z4_EndWall",   "Zone4_Corridor", (z4[0]+575, z4[1]+0,    200), (50,   550, 450), "end_blue")
    for i in range(4):
        px = -360.0 + i * 240.0
        spawn_box(f"Z4_Pillar_{i}", "Zone4_Corridor", (z4[0]+px, z4[1]+210, 200), (70, 70, 420), "white")
    spawn_box("Z4_SunDeck", "Zone4_Corridor", (z4[0]+0, z4[1]+480, -25), (1200, 420, 50), "sundeck")

    # =========================================================================
    # PlayerStart & 4 Named Camera Bookmarks (Roll, Pitch, Yaw in Python!)
    # =========================================================================
    ps = actor_sub.spawn_actor_from_class(
        unreal.PlayerStart,
        unreal.Vector(-320, 0, 120),
        unreal.Rotator(0.0, 0.0, 0.0),
    )
    ps.set_actor_label("PlayerStart_Zone1_Cornell")
    ps.set_folder_path("Cameras")

    spawn_cam("Cam_Z1_Cornell",  (-320, 0, 195),   (0.0, -6.0, 0.0),   82.0)
    spawn_cam("Cam_Z2_ThinWall", (180, 1400, 180), (0.0, -6.0, 180.0), 82.0)
    spawn_cam("Cam_Z3_Dynamic",  (1100, 0, 185),   (0.0, -7.0, 0.0),   82.0)
    spawn_cam("Cam_Z4_Corridor", (920, 1420, 175), (0.0, -4.0, 0.0),   78.0)

    if not level_sub.save_current_level():
        raise RuntimeError(f"Failed to save level {map_path}")

    unreal.log(f"[BrickGI MapGen] SUCCESS: Generated persistent map {map_path}")


if __name__ == "__main__":
    main()
