from pyrevit import revit, DB, UI, forms
from pyrevit.compat import get_elementid_value_func
from collections import defaultdict

get_elementid_value = get_elementid_value_func()

def get_elements_by_workset(w, doc=revit.doc):
    # quickly collect element belonging to a Workset
    # quick filter
    w_filter = DB.ElementWorksetFilter(w.Id)
    # collect with Design Option filter
    w_el_list = DB.FilteredElementCollector(doc) \
        .WherePasses(w_filter) \
        .WhereElementIsNotElementType() \
        .ToElements()
    return w_el_list

# list of categories irrelevant for count
cat_ban_list = [
    -2000260,   # dimensions
    -2000261,   # Automatic Sketch Dimensions
    -2000954,   # railing path extension lines
    -2000045,   # <Sketch>
    -2000067,   # <Stair/Ramp Sketch: Boundary>
    -2000262,   # Constraints
    -2000920,   # Landings
    -2000919,   # Stair runs
    -2000123,   # Supports
    -2000530,   # reference places
    -2000127,   # Balusters
    -2000947,   # Handrail
    -2000946,   # Top Rail
]


def bic_id(bic_name):
    # returns the integer id of a BuiltInCategory (None if it doesn't exist in this Revit version)
    bic = getattr(DB.BuiltInCategory, bic_name, None)
    if bic is None:
        return None
    return get_elementid_value(DB.ElementId(bic))


# categories removed from the list
for _bic_name in [
    "OST_Views",                # Views
    "OST_LegendComponents",     # Legend Components
    "OST_Elev",                 # Elevations
    "OST_HVAC_Zones",           # HVAC Zones
    "OST_MEPSpaces",            # Spaces
    "OST_ProjectInformation",   # Project Information
    "OST_RvtLinks",             # RVT Links
    "OST_Schedules",            # Schedules
    "OST_Site",                 # Site
    "OST_SpotCoordinates",      # Spot Coordinates
    "OST_SpotElevations",       # Spot Elevations
    "OST_SpotSlopes",           # Spot Slopes
]:
    _id = bic_id(_bic_name)
    if _id is not None:
        cat_ban_list.append(_id)

WALLS_CAT_ID = bic_id("OST_Walls")
FINISHES_KEY = "Finishes"
WALLS_KEY = "Walls"


def get_type_name(elem):
    type_elem = elem.Document.GetElement(elem.GetTypeId())
    if type_elem is None:
        return ""
    try:
        return DB.Element.Name.__get__(type_elem) or ""
    except Exception:
        p = type_elem.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        return p.AsString() if p and p.AsString() else ""


def get_list_category(elem, cat_name, cat_id):
    # returns the name used in the list, or None if the element must be ignored
    if cat_id >= 0 or cat_id in cat_ban_list:
        return None
    name_lower = cat_name.lower()
    # DWGs (imports / links)
    if name_lower.endswith(".dwg") or isinstance(elem, DB.ImportInstance):
        return None
    # Walls: type name with "WLF" -> Finishes, the rest -> Walls
    if cat_id == WALLS_CAT_ID:
        if "WLF" in get_type_name(elem).upper():
            return FINISHES_KEY
        return WALLS_KEY
    # everything related to curtain walls / curtain systems -> Walls
    if "curtain" in name_lower or "mullion" in name_lower:
        return WALLS_KEY
    return cat_name


# get DO in model
worksets = DB.FilteredWorksetCollector(revit.doc).OfKind(DB.WorksetKind.UserWorkset).ToWorksets()
# exit in no DO
forms.alert_ifnot(worksets, "No Worksets in model.", exitscript=True)

for w in worksets:
    # get all elements in DO
    all_in_w = get_elements_by_workset(w)

    if all_in_w:

        element_categories = defaultdict(list)
        counter = 0
        # count elements by category
        for elem in all_in_w:
            try:
                cat_name = elem.Category.Name
                cat_id = get_elementid_value(elem.Category.Id)
                list_cat = get_list_category(elem, cat_name, cat_id)
                if list_cat:
                    element_categories[list_cat].append(elem)
                    counter += 1
            except:
                #print (elem.Name, elem.Id)
                pass

        print('\n \n WORKSET: {} '.format(w.Name))
        print("\t\t\t Breakdown by Category:")
        for category in element_categories:
            print ("\t\t\t ........{} : {}".format(category, str(len(element_categories[category]))))
        print ("\t\t\t TOTAL : {} elements".format(counter))

    else:
        print("\n \n WORKSET: {} EMPTY".format(w.Name))