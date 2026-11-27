# -*- coding: utf-8 -*-
"""
Wall Heights - AR walls  (modeless window)

- Lists walls whose type name contains "AR_" (e.g. H+A_AR_..., ATR_AR_...)
- Expected rule: base level -> next story level, with base/top offsets
- The window does NOT block Revit: you can keep working in the model
- Clicking rows selects the walls in the model
- Every change is a PREVIEW first (edit the table or use the batch tools);
  nothing touches the model until "Apply" - then all pending changes are
  written in a single transaction
- Edit directly in the table: Top Constraint (dropdown with levels),
  Base Offset and Top Offset (mm)
- Filters: base level, type name "contains", only flagged, only changed
- Flagged walls (top is not the next story level / top attached) are
  skipped by the batch tools; they can still be edited manually
- "Show highlighted wall(s)" = BX, window stays open
- Checked and highlighted rows are treated the same (edits, batch tools,
  selection in the model and Show)

Revit API calls from a modeless window must go through an ExternalEvent,
so every read/write of the model is queued with self._post(...).
"""

__persistentengine__ = True   # keeps the engine alive for the modeless window

import re
import traceback
import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")
clr.AddReference("System")
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Drawing")

from System.Collections.Generic import List

from Autodesk.Revit.DB import (
    FilteredElementCollector, BuiltInParameter,
    Transaction, SubTransaction, Element, ElementId, Wall, WallKind, Level
)
from Autodesk.Revit.UI import (
    RevitCommandId, PostableCommand, IExternalEventHandler, ExternalEvent
)

from System.Windows.Forms import (
    Form, Label, Button, TextBox, CheckBox, ComboBox, ComboBoxStyle, Panel,
    TableLayoutPanel, FlowLayoutPanel, RowStyle, ColumnStyle, SizeType,
    DockStyle, AutoSizeMode, Padding, FlatStyle, BorderStyle, Cursors,
    FormStartPosition, FormBorderStyle, Screen, IWin32Window, TextRenderer,
    Control, Keys, MouseButtons,
    MessageBox, MessageBoxButtons, MessageBoxIcon, DialogResult,
    DataGridView, DataGridViewTextBoxColumn, DataGridViewCheckBoxColumn,
    DataGridViewComboBoxColumn, DataGridViewAutoSizeColumnMode,
    DataGridViewAutoSizeColumnsMode, DataGridViewSelectionMode,
    DataGridViewEditMode, DataGridViewDataErrorContexts,
    DataGridViewCellBorderStyle, DataGridViewHeaderBorderStyle,
    DataGridViewColumnHeadersHeightSizeMode, DataGridViewComboBoxDisplayStyle
)
from System.Drawing import Size, Font, FontStyle, Color

uidoc     = __revit__.ActiveUIDocument
doc       = uidoc.Document
DOC_TITLE = doc.Title

# -------------------------------------------------------------
# CONFIG
# -------------------------------------------------------------
MM  = 304.8          # mm per foot
EPS = 0.01 / MM      # 0.01 mm in feet

# "AR_" preceded by start of name or a non alphanumeric char
# (avoids matching BAR_, CAR_ ...)
PATTERN_AR = re.compile(r'(^|[^A-Z0-9])AR_', re.I)

ALL_LEVELS  = "All levels"
UNCONNECTED = "Unconnected"
EDIT_COLS   = ("chk", "base", "top", "toff")   # columns that propagate to all selected rows

# ---- palette (same family as the Worksets window) ----
def rgb(r, g, b):
    return Color.FromArgb(r, g, b)

C_BG        = rgb(249, 242, 238)
C_TITLE     = rgb(172, 112, 90)
C_SUB       = rgb(130, 118, 112)
C_TEXT      = rgb(55, 45, 40)
C_HEAD      = rgb(240, 221, 212)
C_ALT       = rgb(249, 238, 233)
C_LINE      = rgb(236, 214, 204)
C_ACCENT    = rgb(168, 115, 96)
C_ACCENT_HV = rgb(186, 133, 113)
C_BTN_BG    = rgb(252, 247, 244)
C_BTN_HV    = rgb(244, 230, 223)
C_BTN_BRD   = rgb(205, 160, 140)
C_SEL       = rgb(232, 206, 194)

C_FLAG      = rgb(250, 212, 175)   # top not next level / attached
C_UNC       = rgb(252, 238, 185)   # unconnected
C_ERR       = rgb(246, 185, 185)   # invalid height
C_CHG       = rgb(210, 228, 248)   # pending change

# -------------------------------------------------------------
# HELPERS
# -------------------------------------------------------------
def show_error():
    MessageBox.Show(traceback.format_exc(), "Wall Heights - Error",
                    MessageBoxButtons.OK, MessageBoxIcon.Error)

# pyRevit cleans the script's global variables when the script finishes,
# but this modeless window keeps running afterwards. A copy of the globals
# is saved at the end of the script (_SCOPE_BACKUP) and restored before
# every UI event / ExternalEvent if they were wiped.
# The check uses only closure variables and the "in" operator (no globals,
# no builtins), so it still works when the scope is empty.
_SCOPE_BACKUP = {}

def safe(fn):
    """Wraps UI event handlers: restores the script scope if needed and shows
    the full Python traceback instead of the generic .NET error dialog."""
    backup = _SCOPE_BACKUP
    scope  = fn.__globals__
    def wrapper(*args):
        if "MessageBox" not in scope:
            scope.update(backup)
        try:
            return fn(*args)
        except:
            show_error()
    wrapper.__name__ = fn.__name__
    return wrapper

def p_double(el, bip):
    p = el.get_Parameter(bip)
    return p.AsDouble() if p else 0.0

def p_int(el, bip):
    p = el.get_Parameter(bip)
    return p.AsInteger() if p else 0

def type_name(wall):
    try:
        t = doc.GetElement(wall.GetTypeId())
        return Element.Name.GetValue(t) if t else ""
    except:
        return ""

def is_unconnected(eid):
    return eid is None or eid == ElementId.InvalidElementId

def fmt_mm(ft):
    v = ft * MM
    if abs(v - round(v)) < 0.05:
        return str(int(round(v)))
    return "{:.1f}".format(v)

def read_mm(txt):
    """Returns feet or None if blank. Raises ValueError if invalid."""
    t = (txt or "").strip().replace(",", ".")
    if not t:
        return None
    return float(t) / MM

# ---- levels (reloaded on Refresh) ----
ALL_LEVEL_LIST = []
LEVELS_BY_NAME = {}
STORY_LEVELS   = []

def load_levels():
    global ALL_LEVEL_LIST, LEVELS_BY_NAME, STORY_LEVELS
    ALL_LEVEL_LIST = sorted(FilteredElementCollector(doc).OfClass(Level).ToElements(),
                            key=lambda l: l.Elevation)
    LEVELS_BY_NAME = dict((l.Name, l) for l in ALL_LEVEL_LIST)
    story = []
    for l in ALL_LEVEL_LIST:
        p = l.get_Parameter(BuiltInParameter.LEVEL_IS_BUILDING_STORY)
        if p is None or p.AsInteger() == 1:
            story.append(l)
    STORY_LEVELS = story or list(ALL_LEVEL_LIST)

load_levels()

def next_story_level(elevation):
    for l in STORY_LEVELS:
        if l.Elevation > elevation + 0.01:
            return l
    return None

def get_basic_walls():
    res = []
    for w in (FilteredElementCollector(doc)
              .OfClass(Wall)
              .WhereElementIsNotElementType()):
        try:
            if w.WallType.Kind != WallKind.Basic:
                continue
            if w.IsStackedWallMember:
                continue
            if doc.GetElement(w.LevelId) is None:
                continue
        except:
            continue
        res.append(w)
    return res

# -------------------------------------------------------------
# AR - DATA MODEL
# Each wall is a dict with the ORIGINAL values (base_off, top, top_off)
# and the PENDING/preview values (p_base_off, p_top, p_top_off).
# -------------------------------------------------------------
def recompute(d):
    """Recalculates preview height, status and change flags from pending values."""
    base_abs = d["level_elev"] + d["p_base_off"]

    if d["p_top"] == UNCONNECTED:
        # stays unconnected -> Revit keeps the unconnected height
        # becomes unconnected -> keep the current absolute top
        d["p_height"] = d["height"] if d["top"] == UNCONNECTED else d["top_abs"] - base_abs
    else:
        d["p_height"] = LEVELS_BY_NAME[d["p_top"]].Elevation + d["p_top_off"] - base_abs

    nxt = d["next"]
    if d["attached"]:
        d["kind"], d["status"] = "flag", "Top attached - read only"
    elif d["p_height"] <= EPS:
        d["kind"], d["status"] = "error", "Invalid: height <= 0"
    elif d["p_top"] == UNCONNECTED:
        d["kind"] = "unc"
        d["status"] = "Unconnected" + (" (next level: '{}')".format(nxt.Name) if nxt else "")
    elif nxt is None:
        d["kind"], d["status"] = "flag", "No story level above base"
    elif d["p_top"] == nxt.Name:
        d["kind"], d["status"] = "ok", "OK"
    else:
        d["kind"] = "flag"
        d["status"] = "Top at '{}' (expected '{}')".format(d["p_top"], nxt.Name)

    d["ch_base"] = abs(d["p_base_off"] - d["base_off"]) > EPS
    d["ch_top"]  = d["p_top"] != d["top"]
    d["ch_toff"] = (d["p_top"] != UNCONNECTED and
                    (d["ch_top"] or abs(d["p_top_off"] - d["top_off"]) > EPS))
    d["changed"] = d["ch_base"] or d["ch_top"] or d["ch_toff"]

def reset_pending(d):
    d["p_base_off"] = d["base_off"]
    d["p_top"]      = d["top"]
    d["p_top_off"]  = d["top_off"]
    recompute(d)

def analyze_ar(walls):
    data = []
    for w in walls:
        try:
            if not w.IsValidObject:
                continue
            tname = type_name(w)
            if not PATTERN_AR.search(tname):
                continue

            base_level = doc.GetElement(w.LevelId)
            base_off   = p_double(w, BuiltInParameter.WALL_BASE_OFFSET)
            top_param  = w.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE)
            top_id     = top_param.AsElementId() if top_param else None
            top_level  = None if is_unconnected(top_id) else doc.GetElement(top_id)
            if not is_unconnected(top_id) and top_level is None:
                continue
            top_off = p_double(w, BuiltInParameter.WALL_TOP_OFFSET)
            height  = p_double(w, BuiltInParameter.WALL_USER_HEIGHT_PARAM)

            if top_level:
                top_abs = top_level.Elevation + top_off
            else:
                top_abs = base_level.Elevation + base_off + height

            d = {
                "wall":       w,
                "id":         w.Id,
                "type":       tname,
                "level":      base_level.Name,
                "level_elev": base_level.Elevation,
                "next":       next_story_level(base_level.Elevation),
                "attached":   p_int(w, BuiltInParameter.WALL_TOP_IS_ATTACHED) == 1,
                "base_off":   base_off,
                "top":        top_level.Name if top_level else UNCONNECTED,
                "top_off":    top_off,
                "height":     height,
                "top_abs":    top_abs,
            }
            reset_pending(d)
            data.append(d)
        except:
            continue

    data.sort(key=lambda d: (d["level_elev"], d["type"]))
    return data

def apply_changes(items):
    """Writes all pending changes in ONE transaction (one sub-transaction
    per wall, so a failing wall does not leave half-applied values)."""
    ok, fails = 0, []
    with Transaction(doc, "AR Walls - Heights / Offsets") as t:
        t.Start()
        for d in items:
            w  = d["wall"]
            st = SubTransaction(doc)
            st.Start()
            try:
                if d["ch_base"]:
                    w.get_Parameter(BuiltInParameter.WALL_BASE_OFFSET).Set(d["p_base_off"])

                if d["ch_top"]:
                    hp = w.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE)
                    if d["p_top"] == UNCONNECTED:
                        hp.Set(ElementId.InvalidElementId)
                        w.get_Parameter(BuiltInParameter.WALL_USER_HEIGHT_PARAM).Set(d["p_height"])
                    else:
                        hp.Set(LEVELS_BY_NAME[d["p_top"]].Id)

                if d["ch_toff"]:
                    w.get_Parameter(BuiltInParameter.WALL_TOP_OFFSET).Set(d["p_top_off"])

                st.Commit()
                ok += 1
            except Exception as ex:
                st.RollBack()
                fails.append("{} - {}".format(w.Id, ex))
        t.Commit()
    return ok, fails

# -------------------------------------------------------------
# EXTERNAL EVENT (runs queued actions inside a valid Revit API context)
# -------------------------------------------------------------
class ActionQueueHandler(IExternalEventHandler):
    def __init__(self, scope, backup):
        self.queue  = []      # list of (key, action)
        self.scope  = scope   # module globals (see _SCOPE_BACKUP)
        self.backup = backup

    def post(self, action, key=None):
        if key is not None:   # keep only the latest action with this key
            self.queue = [(k, a) for k, a in self.queue if k != key]
        self.queue.append((key, action))

    def Execute(self, uiapp):
        if "MessageBox" not in self.scope:
            self.scope.update(self.backup)
        items, self.queue = self.queue, []
        for key, action in items:
            try:
                action(uiapp)
            except:
                show_error()

    def GetName(self):
        return "Wall Heights - AR"

class RevitOwner(IWin32Window):
    """Makes Revit the owner of the window (stays on top of Revit only)."""
    def __init__(self, handle):
        self._handle = handle

    @property
    def Handle(self):
        return self._handle

# -------------------------------------------------------------
# UI
# -------------------------------------------------------------
class WallHeightsForm(Form):
    def __init__(self):
        g = self.CreateGraphics()
        self.k = g.DpiX / 96.0       # DPI scale factor
        g.Dispose()

        self.Text            = "Wall Heights - AR"
        self.Font            = Font("Segoe UI", 9.5)
        self.font_bold       = Font("Segoe UI", 9.5, FontStyle.Bold)
        self.BackColor       = C_BG
        self.ForeColor       = C_TEXT
        self.FormBorderStyle = FormBorderStyle.Sizable
        self.StartPosition   = FormStartPosition.CenterScreen
        wa = Screen.PrimaryScreen.WorkingArea
        self.Size        = Size(min(self.s(1250), int(wa.Width * 0.9)),
                                min(self.s(780), int(wa.Height * 0.9)))
        self.MinimumSize = Size(self.s(900), self.s(520))

        self.handler   = ActionQueueHandler(globals(), _SCOPE_BACKUP)
        self.ext_event = ExternalEvent.Create(self.handler)

        self.walls    = get_basic_walls()
        self.data     = []
        self._loading = False
        self._busy    = False
        self._keep_sel   = None   # multi-selection kept when clicking inside it
        self._edit_group = None   # rows that receive the value being edited

        self._build_ui()
        self._load()
        self.FormClosing += self._on_closing
        self.FormClosed  += self._on_closed

    def s(self, v):
        return int(round(v * self.k))

    # ---------------- WIDGET FACTORIES ----------------
    def _label(self, text, bold=False, color=None, size=None, top=None):
        l = Label()
        l.Text      = text
        l.AutoSize  = True
        l.ForeColor = color or C_TEXT
        if size:
            l.Font = Font("Segoe UI", size, FontStyle.Bold if bold else FontStyle.Regular)
        elif bold:
            l.Font = self.font_bold
        l.Margin = Padding(0, self.s(6) if top is None else top, self.s(6), 0)
        return l

    def _button(self, text, handler, primary=False):
        b = Button()
        b.Text         = text
        b.AutoSize     = True
        b.AutoSizeMode = AutoSizeMode.GrowAndShrink
        b.Padding      = Padding(self.s(10), self.s(3), self.s(10), self.s(3))
        b.Margin       = Padding(0, 0, self.s(8), 0)
        b.FlatStyle    = FlatStyle.Flat
        b.Cursor       = Cursors.Hand
        if primary:
            b.Font      = self.font_bold
            b.BackColor = C_ACCENT
            b.ForeColor = rgb(35, 25, 20)
            b.FlatAppearance.BorderColor        = C_ACCENT
            b.FlatAppearance.MouseOverBackColor = C_ACCENT_HV
            b.MinimumSize = Size(self.s(150), self.s(36))
        else:
            b.BackColor = C_BTN_BG
            b.ForeColor = C_ACCENT
            b.FlatAppearance.BorderColor        = C_BTN_BRD
            b.FlatAppearance.MouseOverBackColor = C_BTN_HV
            b.MinimumSize = Size(0, self.s(32))
        b.Click += handler
        return b

    def _textbox(self, width):
        t = TextBox()
        t.Width       = self.s(width)
        t.BorderStyle = BorderStyle.FixedSingle
        t.Margin      = Padding(0, self.s(3), self.s(14), 0)
        return t

    def _flow(self):
        f = FlowLayoutPanel()
        f.AutoSize      = True
        f.AutoSizeMode  = AutoSizeMode.GrowAndShrink
        f.WrapContents  = True
        f.Dock          = DockStyle.Fill
        f.Margin        = Padding(0, 0, 0, self.s(8))
        f.BackColor     = C_BG
        return f

    def _chip(self, color, text):
        p = Panel()
        p.Size      = Size(self.s(14), self.s(14))
        p.BackColor = color
        p.Margin    = Padding(0, self.s(5), self.s(5), 0)
        return [p, self._label(text, color=C_SUB, top=self.s(3))]

    # ---------------- BUILD ----------------
    def _build_ui(self):
        s = self.s
        main = TableLayoutPanel()
        main.Dock        = DockStyle.Fill
        main.Padding     = Padding(s(18), s(12), s(18), s(12))
        main.ColumnCount = 1
        main.BackColor   = C_BG
        main.ColumnStyles.Add(ColumnStyle(SizeType.Percent, 100))
        self.Controls.Add(main)

        def add_row(ctrl, fill=False):
            main.RowStyles.Add(RowStyle(SizeType.Percent, 100) if fill
                               else RowStyle(SizeType.AutoSize))
            main.Controls.Add(ctrl, 0, main.RowStyles.Count - 1)

        # ---- title ----
        self.lbl_title = self._label("AR walls", bold=True, color=C_TITLE, size=13, top=0)
        add_row(self.lbl_title)
        sub = self._label("Click rows to select the walls in the model. Edit Base Offset, Top Constraint "
                          "and Top Offset directly in the table - nothing changes in the model until Apply.\n"
                          "Checked and highlighted rows work the same way: editing one of them applies the value "
                          "to all checked / highlighted rows that accept it.",
                          color=C_SUB, top=s(2))
        sub.Margin = Padding(0, s(2), 0, s(12))
        add_row(sub)

        # ---- filters ----
        f = self._flow()
        f.Controls.Add(self._label("Base level"))
        self.cb_level = ComboBox()
        self.cb_level.DropDownStyle = ComboBoxStyle.DropDownList
        self.cb_level.FlatStyle     = FlatStyle.Flat
        self.cb_level.Width         = s(180)
        self.cb_level.Margin        = Padding(0, s(2), s(16), 0)
        self.cb_level.SelectedIndexChanged += self._on_filter
        f.Controls.Add(self.cb_level)

        f.Controls.Add(self._label("Type name search"))
        self.txt_name = self._textbox(220)
        self.txt_name.TextChanged += self._on_filter
        f.Controls.Add(self.txt_name)

        self.chk_flag = CheckBox()
        self.chk_flag.Text, self.chk_flag.AutoSize = "Only flagged", True
        self.chk_flag.Margin = Padding(0, s(5), s(14), 0)
        self.chk_flag.CheckedChanged += self._on_filter
        f.Controls.Add(self.chk_flag)

        self.chk_changed = CheckBox()
        self.chk_changed.Text, self.chk_changed.AutoSize = "Only changed", True
        self.chk_changed.Margin = Padding(0, s(5), s(14), 0)
        self.chk_changed.CheckedChanged += self._on_filter
        f.Controls.Add(self.chk_changed)
        add_row(f)

        # ---- grid (inside a panel = light border) ----
        frame = Panel()
        frame.Dock      = DockStyle.Fill
        frame.Padding   = Padding(1)
        frame.BackColor = C_LINE
        frame.Margin    = Padding(0, 0, 0, s(8))
        self._build_grid(frame)
        add_row(frame, fill=True)

        # ---- legend + status ----
        f = self._flow()
        for color, text in ((C_FLAG, "Top not next level / attached"),
                            (C_UNC, "Unconnected"),
                            (C_ERR, "Invalid height"),
                            (C_CHG, "Pending change")):
            for c in self._chip(color, text):
                f.Controls.Add(c)
        self.lbl_status = self._label("", color=C_TEXT, top=s(3))
        self.lbl_status.Margin = Padding(s(20), s(3), 0, 0)
        f.Controls.Add(self.lbl_status)
        add_row(f)

        # ---- batch tools ----
        f = self._flow()
        f.Controls.Add(self._label("Checked / highlighted rows:", bold=True))
        f.Controls.Add(self._button("Check all shown", self._on_check_all))
        b = self._button("Uncheck all", self._on_uncheck_all)
        b.Margin = Padding(0, 0, s(24), 0)
        f.Controls.Add(b)
        f.Controls.Add(self._label("Base offset (mm)"))
        self.txt_base = self._textbox(80)
        f.Controls.Add(self.txt_base)
        f.Controls.Add(self._label("Top offset (mm)"))
        self.txt_top = self._textbox(80)
        f.Controls.Add(self.txt_top)
        f.Controls.Add(self._button("Set offsets", self._on_batch_offsets))
        f.Controls.Add(self._button("Set top to next level", self._on_batch_next_level))
        add_row(f)

        # ---- separator ----
        sep = Panel()
        sep.Height    = 1
        sep.Dock      = DockStyle.Fill
        sep.BackColor = C_LINE
        sep.Margin    = Padding(0, s(4), 0, s(12))
        add_row(sep)

        # ---- bottom: actions | apply ----
        bottom = TableLayoutPanel()
        bottom.AutoSize    = True
        bottom.Dock        = DockStyle.Fill
        bottom.ColumnCount = 2
        bottom.Margin      = Padding(0)
        bottom.ColumnStyles.Add(ColumnStyle(SizeType.Percent, 100))
        bottom.ColumnStyles.Add(ColumnStyle(SizeType.AutoSize))

        left = FlowLayoutPanel()
        left.AutoSize     = True
        left.AutoSizeMode = AutoSizeMode.GrowAndShrink
        left.Margin       = Padding(0)
        left.Controls.Add(self._button("Show highlighted wall(s)", self._on_show))
        self.btn_refresh = self._button("Refresh from model", self._on_refresh)
        left.Controls.Add(self.btn_refresh)
        left.Controls.Add(self._button("Discard all changes", self._on_discard))
        bottom.Controls.Add(left, 0, 0)

        self.btn_apply = self._button("Apply", self._on_apply, primary=True)
        self.btn_apply.Margin = Padding(0)
        bottom.Controls.Add(self.btn_apply, 1, 0)
        add_row(bottom)

    def _build_grid(self, parent):
        s = self.s
        g = DataGridView()
        g.Dock                     = DockStyle.Fill
        g.AllowUserToAddRows       = False
        g.AllowUserToDeleteRows    = False
        g.AllowUserToResizeRows    = False
        g.RowHeadersVisible        = False
        g.SelectionMode            = DataGridViewSelectionMode.FullRowSelect
        g.MultiSelect              = True
        g.EditMode                 = DataGridViewEditMode.EditOnKeystrokeOrF2
        g.BorderStyle              = getattr(BorderStyle, "None")   # "None" is a Python keyword
        g.BackgroundColor          = Color.White
        g.GridColor                = C_LINE
        g.CellBorderStyle          = DataGridViewCellBorderStyle.SingleHorizontal

        g.EnableHeadersVisualStyles   = False
        g.ColumnHeadersBorderStyle    = getattr(DataGridViewHeaderBorderStyle, "None")
        g.ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.DisableResizing
        g.ColumnHeadersHeight         = int(self.Font.Height * 2.4)
        hs = g.ColumnHeadersDefaultCellStyle
        hs.BackColor          = C_HEAD
        hs.ForeColor          = C_TEXT
        hs.SelectionBackColor = C_HEAD
        hs.SelectionForeColor = C_TEXT
        hs.Font               = self.font_bold
        hs.Padding            = Padding(s(6), 0, s(6), 0)

        g.RowTemplate.Height = int(self.Font.Height * 2.1)
        cs = g.DefaultCellStyle
        cs.BackColor          = Color.White
        cs.ForeColor          = C_TEXT
        cs.SelectionBackColor = C_SEL
        cs.SelectionForeColor = C_TEXT
        cs.Padding            = Padding(s(6), 0, s(6), 0)
        g.AlternatingRowsDefaultCellStyle.BackColor = C_ALT

        parent.Controls.Add(g)
        self.grid = g

        def text_col(name, header, readonly=True):
            c = DataGridViewTextBoxColumn()
            c.Name, c.HeaderText, c.ReadOnly = name, header, readonly
            g.Columns.Add(c)
            return c

        chk = DataGridViewCheckBoxColumn()
        chk.Name, chk.HeaderText = "chk", ""
        g.Columns.Add(chk)

        text_col("id", "Id")
        c = text_col("type", "Wall Type")
        c.AutoSizeMode, c.FillWeight, c.MinimumWidth = DataGridViewAutoSizeColumnMode.Fill, 60, s(180)
        text_col("level", "Base Level")
        text_col("base", "Base Offset (mm)", readonly=False)

        top_col = DataGridViewComboBoxColumn()
        top_col.Name, top_col.HeaderText = "top", "Top Constraint"
        top_col.FlatStyle    = FlatStyle.Flat
        top_col.DisplayStyle = DataGridViewComboBoxDisplayStyle.DropDownButton
        top_col.DisplayStyleForCurrentCellOnly = True
        g.Columns.Add(top_col)

        text_col("toff", "Top Offset (mm)", readonly=False)
        text_col("height", "Height (mm)")
        c = text_col("status", "Status")
        c.AutoSizeMode, c.FillWeight, c.MinimumWidth = DataGridViewAutoSizeColumnMode.Fill, 40, s(160)

        g.CellMouseDown                += self._on_cell_mouse_down
        g.CellClick                    += self._on_cell_click
        g.CellBeginEdit                += self._on_begin_edit
        g.CellEndEdit                  += self._on_end_edit
        g.CurrentCellDirtyStateChanged += self._on_dirty
        g.CellValueChanged             += self._on_value_changed
        g.SelectionChanged             += self._on_selection_changed
        g.DataError                    += self._on_data_error

    # ---------------- LOAD / PAINT ----------------
    def _load(self):
        """Reads the model (call only at startup or inside an ExternalEvent)."""
        self.data = analyze_ar(self.walls)

        self._loading = True
        try:
            previous = self.cb_level.SelectedItem
            levels = []
            for d in self.data:
                if d["level"] not in levels:
                    levels.append(d["level"])   # data is sorted by elevation
            self.cb_level.Items.Clear()
            self.cb_level.Items.Add(ALL_LEVELS)
            for name in levels:
                self.cb_level.Items.Add(name)
            idx = self.cb_level.Items.IndexOf(previous) if previous else -1
            self.cb_level.SelectedIndex = idx if idx >= 0 else 0

            self.grid.Rows.Clear()

            top_col = self.grid.Columns["top"]
            top_col.Items.Clear()
            top_col.Items.Add(UNCONNECTED)
            widest = TextRenderer.MeasureText(UNCONNECTED, self.Font).Width
            for l in ALL_LEVEL_LIST:
                top_col.Items.Add(l.Name)
                widest = max(widest, TextRenderer.MeasureText(l.Name, self.Font).Width)
            top_col.DropDownWidth = widest + self.s(30)

            for d in self.data:
                row = self.grid.Rows[self.grid.Rows.Add()]
                row.Tag = d
                row.Cells["chk"].Value   = False
                row.Cells["id"].Value    = str(d["id"])
                row.Cells["type"].Value  = d["type"]
                row.Cells["level"].Value = d["level"]
                self._paint_row(row)

            # size the fixed columns once (header included, so nothing is cut)
            self.grid.AutoResizeColumns(DataGridViewAutoSizeColumnsMode.AllCells)
            top_col.Width = max(top_col.Width, widest + self.s(40))
        finally:
            self._loading = False

        self.lbl_title.Text = "AR walls ({})".format(len(self.data))
        self._apply_filter()

    def _paint_row(self, row):
        d = row.Tag
        was_loading, self._loading = self._loading, True
        try:
            def set_val(col, val):
                cell = row.Cells[col]
                if cell.Value is None or str(cell.Value) != val:
                    cell.Value = val

            set_val("base",   fmt_mm(d["p_base_off"]))
            set_val("top",    d["p_top"])
            set_val("toff",   "-" if d["p_top"] == UNCONNECTED else fmt_mm(d["p_top_off"]))
            set_val("height", fmt_mm(d["p_height"]))
            set_val("status", d["status"])

            ro = d["attached"]
            row.Cells["base"].ReadOnly = ro
            row.Cells["top"].ReadOnly  = ro
            row.Cells["toff"].ReadOnly = ro or d["p_top"] == UNCONNECTED

            st = row.Cells["status"].Style
            st.BackColor = {"flag": C_FLAG, "unc": C_UNC, "error": C_ERR}.get(d["kind"], Color.Empty)
            st.SelectionBackColor = st.BackColor if d["kind"] != "ok" else Color.Empty

            for col, changed in (("base", d["ch_base"]), ("top", d["ch_top"]),
                                 ("toff", d["ch_toff"]), ("height", d["changed"])):
                style = row.Cells[col].Style
                style.BackColor = C_CHG if changed else Color.Empty
                style.Font      = self.font_bold if changed else None
        finally:
            self._loading = was_loading

    def _apply_filter(self):
        self._end_edit()
        was_loading, self._loading = self._loading, True
        try:
            self.grid.CurrentCell = None   # a current row cannot be hidden

            level   = str(self.cb_level.SelectedItem or ALL_LEVELS)
            txt     = self.txt_name.Text.strip().lower()
            only_f  = self.chk_flag.Checked
            only_ch = self.chk_changed.Checked

            for row in self.grid.Rows:
                d = row.Tag
                visible = True
                if level != ALL_LEVELS and d["level"] != level:
                    visible = False
                elif txt and txt not in d["type"].lower():
                    visible = False
                elif only_f and d["kind"] not in ("flag", "error"):
                    visible = False
                elif only_ch and not d["changed"]:
                    visible = False
                row.Visible = visible
        finally:
            self._loading = was_loading
        self._update_status()

    def _update_status(self):
        shown = checked = flagged = pending = 0
        for row in self.grid.Rows:
            d = row.Tag
            if d["changed"]:
                pending += 1
            if not row.Visible:
                continue
            shown += 1
            if row.Cells["chk"].Value:
                checked += 1
            if d["kind"] in ("flag", "error"):
                flagged += 1
        self.lbl_status.Text = "Shown: {} / {}    Checked: {}    Flagged shown: {}    Pending changes: {}".format(
            shown, len(self.data), checked, flagged, pending)
        self.btn_apply.Text = "Apply ({})".format(pending) if pending else "Apply"

    # ---------------- HELPERS ----------------
    def _end_edit(self):
        if self.grid.IsCurrentCellInEditMode:
            self.grid.EndEdit()

    def _checked_rows(self):
        return [row for row in self.grid.Rows
                if row.Visible and row.Cells["chk"].Value]

    def _selected_ids(self):
        """Walls that are highlighted OR checked (visible rows only)."""
        return [row.Tag["id"] for row in self.grid.Rows
                if row.Visible and (row.Selected or row.Cells["chk"].Value)]

    def _sync_revit_selection(self):
        ids = self._selected_ids()
        self._post(lambda uiapp: self._rv_select(uiapp, ids), key="select")

    def _pending(self):
        return [d for d in self.data if d["changed"]]

    def _repaint_all(self):
        for row in self.grid.Rows:
            self._paint_row(row)

    def _set_busy(self, busy):
        self._busy = busy
        self.UseWaitCursor       = busy
        self.btn_apply.Enabled   = not busy
        self.btn_refresh.Enabled = not busy

    # ---------------- REVIT (ExternalEvent) ----------------
    def _post(self, action, key=None):
        self.handler.post(action, key)
        self.ext_event.Raise()

    def _doc_ok(self, uiapp, warn=False):
        try:
            ad = uiapp.ActiveUIDocument
            ok = doc.IsValidObject and ad is not None and ad.Document.Equals(doc)
        except:
            ok = False
        if not ok and warn:
            MessageBox.Show("The active model is not '{}'.\nSwitch back to it and try again.".format(DOC_TITLE),
                            "Wall Heights", MessageBoxButtons.OK, MessageBoxIcon.Warning)
        return ok

    def _rv_select(self, uiapp, ids):
        if not self._doc_ok(uiapp):
            return
        ids = [i for i in ids if doc.GetElement(i) is not None]
        uiapp.ActiveUIDocument.Selection.SetElementIds(List[ElementId](ids))

    def _rv_show(self, uiapp, ids):
        if not self._doc_ok(uiapp, warn=True):
            return
        self._rv_select(uiapp, ids)
        uiapp.PostCommand(RevitCommandId.LookupPostableCommandId(PostableCommand.SelectionBox))

    def _rv_apply(self, uiapp, items, show_ids=None):
        try:
            if not self._doc_ok(uiapp, warn=True):
                return
            valid = [d for d in items if d["wall"].IsValidObject]
            gone  = len(items) - len(valid)
            ok, fails = apply_changes(valid)

            self.walls = get_basic_walls()
            self._load()

            txt = "Done!\n\nApplied: {}\nFailed: {}".format(ok, len(fails))
            if gone:
                txt += "\nNo longer in the model (deleted?): {}".format(gone)
            if fails:
                txt += "\n\n" + "\n".join(fails[:15])
            MessageBox.Show(txt, "Result", MessageBoxButtons.OK, MessageBoxIcon.Information)

            if show_ids:
                self._rv_show(uiapp, show_ids)
        finally:
            self._set_busy(False)

    def _rv_refresh(self, uiapp):
        try:
            if not self._doc_ok(uiapp, warn=True):
                return
            load_levels()
            self.walls = get_basic_walls()
            self._load()
        finally:
            self._set_busy(False)

    def _validate_pending(self):
        """Returns pending items ready to apply, or None (with a message)."""
        self._end_edit()
        items = self._pending()
        if not items:
            MessageBox.Show("There are no pending changes.", "Apply",
                            MessageBoxButtons.OK, MessageBoxIcon.Information)
            return None
        bad = [d for d in items if d["kind"] == "error"]
        if bad:
            MessageBox.Show("{} walls have an invalid height (<= 0).\n"
                            "Fix or discard them before applying (use 'Only changed').".format(len(bad)),
                            "Apply", MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return None
        return items

    # ---------------- GRID EVENTS ----------------
    def _selected_visible_rows(self):
        return [self.grid.SelectedRows[i] for i in range(self.grid.SelectedRows.Count)
                if self.grid.SelectedRows[i].Visible]

    def _group_for(self, row, include_checked=True):
        """Rows that should receive an edit made on 'row':
        - all highlighted rows, if 'row' is part of a multi-selection
        - all checked rows, if 'row' is checked
        (the checkbox column itself only propagates to highlighted rows)"""
        group = [row]

        if self._keep_sel and row in self._keep_sel:
            sel = list(self._keep_sel)
        else:
            sel = self._selected_visible_rows()
            if row not in sel or len(sel) < 2:
                sel = []
        for r in sel:
            if r not in group:
                group.append(r)

        if include_checked and row.Cells["chk"].Value:
            for r in self._checked_rows():
                if r not in group:
                    group.append(r)
        return group

    @safe
    def _on_cell_mouse_down(self, s, e):
        # Clicking (without Ctrl/Shift) on an editable cell of a row that is
        # part of a multi-selection would reset the selection to that row.
        # Remember the selection so the click can restore it and edit all.
        self._keep_sel = None
        if e.RowIndex < 0 or e.ColumnIndex < 0 or e.Button != MouseButtons.Left:
            return
        if Control.ModifierKeys != getattr(Keys, "None"):
            return
        if self.grid.Columns[e.ColumnIndex].Name not in EDIT_COLS:
            return
        row = self.grid.Rows[e.RowIndex]
        sel = self._selected_visible_rows()
        if row.Selected and len(sel) > 1:
            self._keep_sel = sel

    @safe
    def _on_cell_click(self, s, e):
        # single click opens the editor (and the dropdown) on editable cells
        if e.RowIndex < 0 or e.ColumnIndex < 0:
            return
        if self._keep_sel:
            self._loading = True          # don't spam Revit while restoring
            try:
                for r in self._keep_sel:
                    r.Selected = True
            finally:
                self._loading = False
            self._sync_revit_selection()
        elif self.grid.SelectedRows.Count != 1:
            return
        col  = self.grid.Columns[e.ColumnIndex].Name
        cell = self.grid.Rows[e.RowIndex].Cells[e.ColumnIndex]
        if col in ("base", "toff", "top") and not cell.ReadOnly:
            self.grid.BeginEdit(True)
            if col == "top" and self.grid.EditingControl is not None:
                self.grid.EditingControl.DroppedDown = True

    @safe
    def _on_begin_edit(self, s, e):
        col = self.grid.Columns[e.ColumnIndex].Name
        self._edit_group = self._group_for(self.grid.Rows[e.RowIndex],
                                           include_checked=(col != "chk"))

    @safe
    def _on_end_edit(self, s, e):
        self._edit_group = None
        self._keep_sel   = None

    def _set_pending(self, d, col, val):
        """Applies one edited value to a wall. False = this wall doesn't accept it."""
        if d["attached"]:
            return False
        if col == "base":
            d["p_base_off"] = val
        elif col == "toff":
            if d["p_top"] == UNCONNECTED:
                return False
            d["p_top_off"] = val
        elif col == "top":
            d["p_top"] = val
        return True

    @safe
    def _on_dirty(self, s, e):
        # commit checkbox / dropdown immediately (text cells commit on leave)
        if self.grid.IsCurrentCellDirty and self.grid.CurrentCell is not None:
            col = self.grid.Columns[self.grid.CurrentCell.ColumnIndex].Name
            if col in ("chk", "top"):
                self.grid.CommitEdit(DataGridViewDataErrorContexts.Commit)

    @safe
    def _on_value_changed(self, s, e):
        if self._loading or e.RowIndex < 0:
            return
        row = self.grid.Rows[e.RowIndex]
        col = self.grid.Columns[e.ColumnIndex].Name
        if col not in EDIT_COLS:
            return

        group = self._edit_group or self._group_for(row, include_checked=(col != "chk"))
        if row not in group:
            group = [row] + group

        if col == "chk":
            value = bool(row.Cells["chk"].Value)
            self._loading = True
            try:
                for r in group:
                    r.Cells["chk"].Value = value
            finally:
                self._loading = False
            self._update_status()
            self._sync_revit_selection()
            return

        # read the new value from the edited cell
        if col == "top":
            v = row.Cells["top"].Value
            val = str(v) if v else None
        else:
            try:
                val = read_mm(str(row.Cells[col].Value or ""))
            except ValueError:
                val = None   # invalid input -> previous value is restored

        for r in group:
            if val is not None:
                self._set_pending(r.Tag, col, val)   # rows that don't accept it are ignored
            recompute(r.Tag)
            self._paint_row(r)
        self._update_status()

    @safe
    def _on_selection_changed(self, s, e):
        if self._loading:
            return
        self._sync_revit_selection()

    def _on_data_error(self, s, e):
        e.ThrowException = False

    # ---------------- FILTER / CHECK ----------------
    @safe
    def _on_filter(self, s, e):
        if not self._loading:
            self._apply_filter()

    @safe
    def _on_check_all(self, s, e):
        self._end_edit()
        for row in self.grid.Rows:
            if row.Visible:
                row.Cells["chk"].Value = True
        self._update_status()
        self._sync_revit_selection()

    @safe
    def _on_uncheck_all(self, s, e):
        self._end_edit()
        for row in self.grid.Rows:
            row.Cells["chk"].Value = False
        self._update_status()
        self._sync_revit_selection()

    # ---------------- BATCH (preview only) ----------------
    def _batch(self, fn):
        rows = [row for row in self.grid.Rows
                if row.Visible and (row.Selected or row.Cells["chk"].Value)]
        if not rows:
            MessageBox.Show("No checked or highlighted rows in the list.", "Batch edit",
                            MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        done, skipped = 0, 0
        for row in rows:
            d = row.Tag
            if d["attached"] or d["kind"] == "flag":
                skipped += 1
                continue
            if fn(d) is False:
                skipped += 1
                continue
            recompute(d)
            self._paint_row(row)
            done += 1
        self._update_status()
        if skipped:
            MessageBox.Show("Preview updated for {} walls.\n{} flagged / not applicable walls were skipped.".format(
                done, skipped), "Batch edit", MessageBoxButtons.OK, MessageBoxIcon.Information)

    @safe
    def _on_batch_offsets(self, s, e):
        self._end_edit()
        try:
            b = read_mm(self.txt_base.Text)
            t = read_mm(self.txt_top.Text)
        except ValueError:
            MessageBox.Show("Invalid offset value.", "Batch edit",
                            MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return
        if b is None and t is None:
            MessageBox.Show("Fill base offset and/or top offset.", "Batch edit",
                            MessageBoxButtons.OK, MessageBoxIcon.Warning)
            return

        def fn(d):
            if b is not None:
                d["p_base_off"] = b
            if t is not None:
                d["p_top_off"] = t
        self._batch(fn)

    @safe
    def _on_batch_next_level(self, s, e):
        self._end_edit()

        def fn(d):
            if d["next"] is None:
                return False
            d["p_top"] = d["next"].Name
        self._batch(fn)

    @safe
    def _on_discard(self, s, e):
        self._end_edit()
        pending = self._pending()
        if not pending:
            return
        if MessageBox.Show("Discard {} pending changes?".format(len(pending)), "Discard",
                           MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes:
            return
        for d in pending:
            reset_pending(d)
        self._repaint_all()
        self._apply_filter()

    # ---------------- APPLY / REFRESH / SHOW ----------------
    @safe
    def _on_apply(self, s, e):
        if self._busy:
            return
        items = self._validate_pending()
        if items is None:
            return
        if MessageBox.Show("Apply changes to {} walls?".format(len(items)), "Apply",
                           MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes:
            return
        self._set_busy(True)
        self._post(lambda uiapp: self._rv_apply(uiapp, items))

    @safe
    def _on_refresh(self, s, e):
        if self._busy:
            return
        self._end_edit()
        pending = self._pending()
        if pending and MessageBox.Show(
                "Refreshing discards {} pending changes. Continue?".format(len(pending)),
                "Refresh", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes:
            return
        self._set_busy(True)
        self._post(self._rv_refresh)

    @safe
    def _on_show(self, s, e):
        self._end_edit()
        ids = self._selected_ids()
        if not ids:
            MessageBox.Show("Check or highlight one or more rows in the list first.",
                            "Show", MessageBoxButtons.OK, MessageBoxIcon.Information)
            return

        # pending changes stay as preview; the walls are shown as they are in the model
        self._post(lambda uiapp: self._rv_show(uiapp, ids))

    # ---------------- CLOSE ----------------
    @safe
    def _on_closing(self, s, e):
        self._end_edit()
        pending = self._pending()
        if pending and MessageBox.Show(
                "Discard {} pending changes and close?".format(len(pending)), "Close",
                MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes:
            e.Cancel = True

    def _on_closed(self, s, e):
        try:
            self.ext_event.Dispose()
        except:
            pass


# -------------------------------------------------------------
# ENTRY POINT  (modeless: Show, not ShowDialog)
# -------------------------------------------------------------
if __name__ == "__main__":
    _SCOPE_BACKUP.update(globals())   # snapshot of the full script scope
    form = WallHeightsForm()
    try:
        form.Show(RevitOwner(__revit__.MainWindowHandle))
    except:
        form.Show()
