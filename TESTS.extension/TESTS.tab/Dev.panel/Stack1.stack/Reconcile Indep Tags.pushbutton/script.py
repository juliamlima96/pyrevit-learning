 # -*- coding: utf-8 -*-

# ╦╔╦╗╔═╗╔═╗╦═╗╔╦╗╔═╗
# ║║║║╠═╝║ ║╠╦╝ ║ ╚═╗
# ╩╩ ╩╩  ╚═╝╩╚═ ╩ ╚═╝
#==================================================
#.NET Imports
import clr
clr.AddReference('System')
clr.AddReference("System.Core")

from Autodesk.Revit.DB import *
from Autodesk.Revit.UI import *
from System.Collections.Generic import List
from pyrevit import forms

# ╦  ╦╔═╗╦═╗╦╔═╗╔╗ ╦  ╔═╗╔═╗
# ╚╗╔╝╠═╣╠╦╝║╠═╣╠╩╗║  ║╣ ╚═╗
#  ╚╝ ╩ ╩╩╚═╩╩ ╩╚═╝╩═╝╚═╝╚═╝
#==================================================
app    = __revit__.Application
uidoc  = __revit__.ActiveUIDocument
doc    = __revit__.ActiveUIDocument.Document #type:Document


# ╔╦╗╔═╗╦╔╗╔
# ║║║╠═╣║║║║
# ╩ ╩╩ ╩╩╝╚╝

#==================================================
#LIST INDEPENDENT TAGS
#==================================================

all_ind_tags = (
    FilteredElementCollector(doc)
    .OfClass(IndependentTag)
    .WhereElementIsNotElementType()
    .ToElements()
)

orphaned_ind_tags = []
orphaned_floor =[]
orphaned_ceiling =[]
orphaned_wall =[]

for tag in all_ind_tags:

    #filter orphaned tags
    if not tag.IsOrphaned:
        continue

    #get tag view
    view = doc.GetElement(tag.OwnerViewId)
    if view is None:
        continue

    #get tag level
    tag_level = view.GenLevel
    if tag_level is None:
        print("Tag {}, Category {} has no associated level".format(tag.Id.Value, tag.Category.Name))
        continue
        
    orphaned_ind_tags.append((tag, view, tag_level))

print("Total Independent Tags:", len(all_ind_tags))
print("Orphaned Independent Tags:", len(orphaned_ind_tags))
print("==================================================")

for tag, view, tag_level in orphaned_ind_tags:
    if tag.Category.Name == "Floor Tags":
        orphaned_floor.append((tag, view, tag_level))

    if tag.Category.Name == "Ceiling Tags":
        orphaned_ceiling.append((tag, view, tag_level))

    if tag.Category.Name == "Wall Tags":
        orphaned_wall.append((tag, view, tag_level))

for tag, view, tag_level in orphaned_floor:
    print("Tag ID: {} | Tag Category: {} | Tag Level: {}".format(tag.Id, tag.Category.Name, tag_level.Name))
print("Total Orphaned Floor Tags: ", len(orphaned_floor))
print("====================================================")

for tag, view, tag_level in orphaned_ceiling:
    print("Tag ID: {} | Tag Category: {} | Tag Level: {}".format(tag.Id, tag.Category.Name, tag_level.Name))
print("Total Orphaned Ceiling Tags: ", len(orphaned_ceiling))
print("====================================================")

for tag, view, tag_level in orphaned_wall:
    print("Tag ID: {} | Tag Category: {} | Tag Level: {}".format(tag.Id, tag.Category.Name, tag_level.Name))
print("Total Orphaned Wall Tags: ", len(orphaned_wall))
print("====================================================")

#==================================================
#LEVELS
#==================================================

all_levels = (FilteredElementCollector(doc).OfClass(Level).ToElements())
level_names = [level.Name for level in all_levels]

#==================================================
#COLLECT REVIT LINKS
#==================================================

linked_floors =[]
linked_ceilings =[]
linked_walls =[]

#all links
links = (
    FilteredElementCollector(doc).
    OfClass(RevitLinkInstance).
    ToElements()
)
for link in links:
    link_doc = link.GetLinkDocument()

    if link_doc is None:
        continue

    level_link = None
    for level in all_levels:
        if level.Name in link.Name:
            level_link = level
            break

    # Skip links without matching level
    if level_link is None:
        print("No level found for link: {}".format(link.Name))
        print("==================================================")
        continue

    #get floors in links         
    floors =(
        FilteredElementCollector(link_doc)
        .OfCategory(BuiltInCategory.OST_Floors)
        .WhereElementIsNotElementType()
        .ToElements()
    )

    ceilings =(
        FilteredElementCollector(link_doc)
        .OfCategory(BuiltInCategory.OST_Ceilings)
        .WhereElementIsNotElementType()
        .ToElements()
    )

    walls =(
        FilteredElementCollector(link_doc)
        .OfCategory(BuiltInCategory.OST_Walls)
        .WhereElementIsNotElementType()
        .ToElements()
    )

    for floor in floors:
        linked_floors.append((link, level_link, floor))

    for ceiling in ceilings:
        linked_ceilings.append((link, level_link, ceiling))

    for wall in walls:
        linked_walls.append((link, level_link, walls))

print ("Linked floors: ", len(linked_floors))
print ("Linked Ceilings: ", len(linked_ceilings))
print ("Linked Walls: ", len(linked_walls))
print("====================================================")

#===========================================================================
#  ______ _      ____   ____  _____   _____ 
# |  ____| |    / __ \ / __ \|  __ \ / ____|
# | |__  | |   | |  | | |  | | |__) | (___  
# |  __| | |   | |  | | |  | |  _  / \___ \ 
# | |    | |___| |__| | |__| | | \ \ ____) |
# |_|    |______\____/ \____/|_|  \_\_____/ 
#===========================================================================
#==================================================
# MATCH FLOOR TAGS AND LINKS BY LEVEL
#==================================================
all_matches = []

for tag, view, tag_level in orphaned_floor:
    temp_floors = []
    matching_floors = []
    matching_floor_names = []

    selected_tag = tag

    #filter floors by level
    for link, level_link, floor in linked_floors:   
        if tag_level.Name == level_link.Name:
            temp_floors.append((link, floor, level_link))

#==================================================
# MATCH TAGS AND FLOORS BY POSITION
#==================================================

    #Get tag position
    tag_position = selected_tag.TagHeadPosition

    #Get floor bounding box
    for link, floor, level_link in temp_floors:

        bbox = floor.get_BoundingBox(None)
        if bbox is None:
            continue

        #Compare tag position with room bounding box
        X_match = bbox.Min.X <= tag_position.X <= bbox.Max.X 
        Y_match = bbox.Min.Y <= tag_position.Y <= bbox.Max.Y

        if X_match and Y_match:
            matching_floors.append((link, floor ,level_link))

            floor_type = floor.FloorType.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
            matching_floor_names.append(floor_type)
            all_matches.append(floor_type)
        
            print("MATCH FOUND")
            print("Tag ID: {}".format(selected_tag.Id.Value))
            print("Floor Type: {}".format(floor_type))
            print("Floor ID: {}".format(floor.Id.Value))
            print("Link ID: {}".format(link.Id.Value))
            print("Level: {}".format(level_link.Name))
            print("==================================================")

#==================================================
# FLOOR SELECTION (IF APPLIES)
#==================================================

    selected_floor = None
    if len(matching_floors) == 1:
        selected_floor = matching_floors[0]

    elif len(matching_floors) > 1:
        floor_options ={}

        floor_references = List[Reference]()

        for link, floor, level_link in matching_floors:

            # Create reference to floor in linked model
            floor_ref = Reference(floor).CreateLinkReference(link)

            floor_references.Add(floor_ref)

        # Open tag view
        if uidoc.ActiveView.Id != view.Id:
            uidoc.ActiveView = view

        # Select linked floors
        uidoc.Selection.SetReferences(floor_references)

        print("{} linked floors selected.".format(
            len(floor_references)
        ))

        #zoom
        points_x = [tag_position.X]
        points_y = [tag_position.Y]

        padding = 10.0
        min_x = min(points_x) - padding
        max_x = max(points_x) + padding
        min_y = min(points_y) - padding
        max_y = max(points_y) + padding

        corner1 = XYZ(min_x, min_y, 0)
        corner2 = XYZ(max_x, max_y, 0)

        #find the open UIView
        for ui_view in uidoc.GetOpenUIViews():
            if ui_view.ViewId == view.Id:
                ui_view.ZoomAndCenterRectangle(corner1, corner2)
                break

        #select floor from list
        for link, floor, level_link in matching_floors:
            floor_type = floor.FloorType.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
        # Get Floor Area
            area_param = floor.get_Parameter(
            BuiltInParameter.HOST_AREA_COMPUTED
            )

            if area_param and area_param.HasValue:
                floor_area = area_param.AsDouble()
            else:
                floor_area = None

            floor_area_m2 = UnitUtils.ConvertFromInternalUnits(
            floor_area,
            UnitTypeId.SquareMeters
            )
            label = "{} | Area: {: .2f} m2 |Floor Id: {} | Link Id: {} | Level: {}".format(
                floor_type,
                floor_area_m2,
                floor.Id.Value,
                link.Id.Value,
                level_link.Name
            )

            floor_options[label] = (link, floor, level_link)

        selection = forms.SelectFromList.show(
            sorted(floor_options.keys()),
            title="Select a floor to reconcile the tag with",
            button_name="Select Floor",
            multiselect=False
        )

        if selection is not None:
            selected_floor = floor_options[selection]

#==================================================
# RESULTS AND NEW TAG INFORMATION
#==================================================

    if selected_floor is not None:

        selected_link, selected_floor_element, level_link = selected_floor

        print("Selected Floors: 1")
        print("Floor ID: {}".format(selected_floor_element.Id.Value))
        print("Floor type: {}".format(selected_floor_element.FloorType.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()))
        print("Link ID: {}".format(selected_link.Id.Value))
        print("Level: {}".format(level_link.Name))

        #Original tag information
        tag_position = selected_tag.TagHeadPosition
        tag_orientation = selected_tag.TagOrientation
        tag_type_id = selected_tag.GetTypeId()
        tag_view_id = selected_tag.OwnerViewId

        #Linked Floor Reference
        floor_ref = Reference(selected_floor_element)
        linked_floor_ref = floor_ref.CreateLinkReference(selected_link)

    else:
        print("Selected Floors: 0")        

#==================================================
# TEST TRANSACTION
#==================================================   

    t = Transaction(doc, 'Reconcile Floor Tag')
    t.Start()
    try:

        new_tag = IndependentTag.Create(
            doc,
            tag_type_id,
            tag_view_id,
            linked_floor_ref,
            False,
            tag_orientation,
            tag_position
        )

        if new_tag is None:
            raise Exception ("failed to create floor tag")

        # Validate the tagged element
        doc.Regenerate()

        # Validate new Floor Tag reference
        tagged_ids = new_tag.GetTaggedElementIds()

        is_correct = False

        for tagged_id in tagged_ids:

            if (tagged_id.LinkInstanceId == selected_link.Id and
                tagged_id.LinkedElementId == selected_floor_element.Id):

                is_correct = True
                break

        if not is_correct:
            raise Exception(
                "New tag references the wrong Floor."
            )

        if new_tag.IsOrphaned:
            raise Exception("New Floor Tag is orphaned.")

        print("New Floor Tag created successfully.")
        print("Old Tag ID: {}".format(selected_tag.Id.Value))
        print("New Tag ID: {}".format(new_tag.Id.Value))

        # Delete original tag only after validation
        old_tag_id = selected_tag.Id.Value
        deleted_ids = doc.Delete(selected_tag.Id)

        t.Commit()

        print("Transaction committed successfully.")

    except Exception as e:

        print("ERROR: {}".format(str(e)))

        if t.GetStatus() == TransactionStatus.Started:
            t.RollBack()
            print("Transaction rolled back.")

#===========================================================================
#  _____ ______ _____ _      _____ _   _  _____  _____ 
# / ____|  ____|_   _| |    |_   _| \ | |/ ____|/ ____|
#| |    | |__    | | | |      | | |  \| | |  __| (___  
#| |    |  __|   | | | |      | | | . ` | | |_ |\___ \ 
#| |____| |____ _| |_| |____ _| |_| |\  | |__| |____) |
# \_____|______|_____|______|_____|_| \_|\_____|_____/ 
#===========================================================================
#==================================================
# MATCH CEILING TAGS AND LINKS BY LEVEL
#==================================================
all_matches = []

for tag, view, tag_level in orphaned_ceiling:
    temp_ceilings = []
    matching_ceilings = []
    matching_ceiling_names = []

    selected_tag = tag

    #filter ceilings by level
    for link, level_link, ceiling in linked_ceilings:   
        if tag_level.Name == level_link.Name:
            temp_ceilings.append((link, ceiling, level_link))

#==================================================
# MATCH TAGS AND ceilingS BY POSITION
#==================================================

    #Get tag position
    tag_position = selected_tag.TagHeadPosition

    #Get ceiling bounding box
    for link, ceiling, level_link in temp_ceilings:

        bbox = ceiling.get_BoundingBox(None)
        if bbox is None:
            continue

        #Compare tag position with room bounding box
        X_match = bbox.Min.X <= tag_position.X <= bbox.Max.X 
        Y_match = bbox.Min.Y <= tag_position.Y <= bbox.Max.Y

        if X_match and Y_match:
            matching_ceilings.append((link, ceiling ,level_link))

            # Get Ceiling Type
            link_doc = link.GetLinkDocument()
            ceiling_type = link_doc.GetElement(ceiling.GetTypeId())
            ceiling_type_name = ceiling_type.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
            matching_ceiling_names.append(ceiling_type)
            all_matches.append(ceiling_type)
        
            print("MATCH FOUND")
            print("Tag ID: {}".format(selected_tag.Id.Value))
            print("ceiling Type: {}".format(ceiling_type_name))
            print("ceiling ID: {}".format(ceiling.Id.Value))
            print("Link ID: {}".format(link.Id.Value))
            print("Level: {}".format(level_link.Name))
            print("==================================================")

#==================================================
# ceiling SELECTION (IF APPLIES)
#==================================================

    selected_ceiling = None
    if len(matching_ceilings) == 1:
        selected_ceiling = matching_ceilings[0]

    elif len(matching_ceilings) > 1:
        ceiling_options ={}

        ceiling_references = List[Reference]()

        for link, ceiling, level_link in matching_ceilings:

            # Create reference to ceiling in linked model
            ceiling_ref = Reference(ceiling).CreateLinkReference(link)

            ceiling_references.Add(ceiling_ref)

        # Open tag view
        if uidoc.ActiveView.Id != view.Id:
            uidoc.ActiveView = view

        # Select linked ceilings
        uidoc.Selection.SetReferences(ceiling_references)

        print("{} linked ceilings selected.".format(
            len(ceiling_references)
        ))

        #zoom
        points_x = [tag_position.X]
        points_y = [tag_position.Y]

        padding = 10.0
        min_x = min(points_x) - padding
        max_x = max(points_x) + padding
        min_y = min(points_y) - padding
        max_y = max(points_y) + padding

        corner1 = XYZ(min_x, min_y, 0)
        corner2 = XYZ(max_x, max_y, 0)

        #find the open UIView
        for ui_view in uidoc.GetOpenUIViews():
            if ui_view.ViewId == view.Id:
                ui_view.ZoomAndCenterRectangle(corner1, corner2)
                break

        #select ceiling from list
        for link, ceiling, level_link in matching_ceilings:
            ceiling_type = ceiling_type.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
        # Get ceiling Area
            area_param = ceiling.get_Parameter(
            BuiltInParameter.HOST_AREA_COMPUTED
            )

            if area_param and area_param.HasValue:
                ceiling_area = area_param.AsDouble()
            else:
                ceiling_area = None

            ceiling_area_m2 = UnitUtils.ConvertFromInternalUnits(
            ceiling_area,
            UnitTypeId.SquareMeters
            )
            label = "{} | Area: {: .2f} m2 |ceiling Id: {} | Link Id: {} | Level: {}".format(
                ceiling_type,
                ceiling_area_m2,
                ceiling.Id.Value,
                link.Id.Value,
                level_link.Name
            )

            ceiling_options[label] = (link, ceiling, level_link)

        selection = forms.SelectFromList.show(
            sorted(ceiling_options.keys()),
            title="Select a ceiling to reconcile the tag with",
            button_name="Select ceiling",
            multiselect=False
        )

        if selection is not None:
            selected_ceiling = ceiling_options[selection]

#==================================================
# RESULTS AND NEW TAG INFORMATION
#==================================================

    if selected_ceiling is not None:

        selected_link, selected_ceiling_element, level_link = selected_ceiling

        print("Selected ceilings: 1")
        print("ceiling ID: {}".format(selected_ceiling_element.Id.Value))
        print("ceiling type: {}".format(selected_ceiling_element.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()))
        print("Link ID: {}".format(selected_link.Id.Value))
        print("Level: {}".format(level_link.Name))

        #Original tag information
        tag_position = selected_tag.TagHeadPosition
        tag_orientation = selected_tag.TagOrientation
        tag_type_id = selected_tag.GetTypeId()
        tag_view_id = selected_tag.OwnerViewId

        #Linked ceiling Reference
        ceiling_ref = Reference(selected_ceiling_element)
        linked_ceiling_ref = ceiling_ref.CreateLinkReference(selected_link)

    else:
        print("Selected ceilings: 0")        

#==================================================
# TEST TRANSACTION
#==================================================   

    t = Transaction(doc, 'Reconcile ceiling Tag')
    t.Start()
    try:

        new_tag = IndependentTag.Create(
            doc,
            tag_type_id,
            tag_view_id,
            linked_ceiling_ref,
            False,
            tag_orientation,
            tag_position
        )

        if new_tag is None:
            raise Exception ("failed to create ceiling tag")

        # Validate the tagged element
        doc.Regenerate()

        # Validate new ceiling Tag reference
        tagged_ids = new_tag.GetTaggedElementIds()

        is_correct = False

        for tagged_id in tagged_ids:

            if (tagged_id.LinkInstanceId == selected_link.Id and
                tagged_id.LinkedElementId == selected_ceiling_element.Id):

                is_correct = True
                break

        if not is_correct:
            raise Exception(
                "New tag references the wrong ceiling."
            )

        if new_tag.IsOrphaned:
            raise Exception("New ceiling Tag is orphaned.")

        print("New ceiling Tag created successfully.")
        print("Old Tag ID: {}".format(selected_tag.Id.Value))
        print("New Tag ID: {}".format(new_tag.Id.Value))

        # Delete original tag only after validation
        old_tag_id = selected_tag.Id.Value
        deleted_ids = doc.Delete(selected_tag.Id)

        t.Commit()

        print("Transaction committed successfully.")

    except Exception as e:

        print("ERROR: {}".format(str(e)))

        if t.GetStatus() == TransactionStatus.Started:
            t.RollBack()
            print("Transaction rolled back.")



