"""现代浅色工作台主题：冷静灰画布、白色卡片、细发丝分隔与克制的品牌蓝强调。

纯标准库 ttk 样式，不引入第三方依赖。白色卡片使用 ``tk.Frame`` 描边承载，卡片内部
ttk Frame/Label 统一白底，避免「白卡嵌灰条」的拼贴感；卡片之间的留白透出画布灰。
"""

from __future__ import annotations

PALETTE = {
    "bg": "#F2F4F8", "panel": "#FFFFFF", "recessed": "#F5F7FA", "subtle": "#E8ECF3",
    "line": "#DCE2EC", "line_strong": "#C2CCDA", "text": "#1B2434", "muted": "#4F5D73",
    "subtle_text": "#7A8699", "accent": "#1F5BD6", "accent_hover": "#3570E3",
    "accent_soft": "#E8F0FF", "accent_pressed": "#1747A8", "gold": "#9A6700",
    "gold_soft": "#FFF4D6", "success": "#1E7F3C", "success_soft": "#E8F6EC",
    "warning": "#B42318", "warning_soft": "#FEF0EE", "danger": "#C81E1E", "danger_soft": "#FDECEC",
    "rarity": ("#6E6E73", "#9A6700", "#0066CC", "#7D3CB5", "#1D8348", "#C94D14"),
}
FONT_UI = "Microsoft YaHei UI"
FONT_MONO = "Cascadia Mono"


def configure_rarity_tags(tree) -> None:
    """给物品清单 Treeview 安装六档品质整行前景色（与仓库清理一致）。"""
    try:
        for rarity, color in enumerate(PALETTE["rarity"]):
            tree.tag_configure(f"rarity_{rarity}", foreground=color)
    except Exception:  # noqa: BLE001 - 纯显示增强
        pass


def rarity_tag(rarity: object) -> tuple[str, ...]:
    """Treeview tags 参数：0..5 使用对应品质色，未知值不强行染色。"""
    try:
        value = int(rarity)
    except (TypeError, ValueError):
        return ()
    return (f"rarity_{value}",) if 0 <= value < len(PALETTE["rarity"]) else ()


def install_theme(root) -> None:
    """给整个 Tk 根窗口安装现代 ttk 主题（失败也不影响功能）。"""
    from tkinter import ttk

    p = PALETTE
    # Windows' native ttk Combobox class binding changes the current value on
    # MouseWheel even when the dropdown is closed. Swallow wheel events at the
    # class level; widget handlers forward scrolling to the outer canvas.
    try:
        for wheel_event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            root.bind_class("TCombobox", wheel_event, lambda _event: "break")
    except Exception:  # noqa: BLE001 - display enhancement must not stop startup
        pass
    try:
        root.configure(bg=p["bg"])
        root.option_add("*Font", (FONT_UI, 10))
        root.option_add("*TCombobox*Listbox.font", (FONT_UI, 10))
        root.option_add("*TCombobox*Listbox.background", p["panel"])
        root.option_add("*TCombobox*Listbox.foreground", p["text"])
        root.option_add("*TCombobox*Listbox.selectBackground", p["accent_soft"])
        root.option_add("*TCombobox*Listbox.selectForeground", p["text"])
        root.option_add("*Listbox.font", (FONT_UI, 10))
        root.option_add("*Listbox.background", p["panel"])
        root.option_add("*Listbox.foreground", p["text"])
        root.option_add("*Listbox.selectBackground", p["accent_soft"])
        root.option_add("*Listbox.selectForeground", p["text"])
        root.option_add("*Listbox.highlightthickness", 0)
        root.option_add("*Listbox.borderwidth", 0)
        root.option_add("*Canvas.highlightthickness", 0)
        root.option_add("*Treeview*Font", (FONT_UI, 9))
    except Exception:  # noqa: BLE001
        pass
    style = ttk.Style(root)
    try:
        if "clam" in style.theme_names():
            style.theme_use("clam")
    except Exception:  # noqa: BLE001
        pass
    try:
        style.configure(".", font=(FONT_UI, 10), background=p["panel"], foreground=p["text"])
        style.configure("TFrame", background=p["panel"])
        style.configure("CanvasBg.TFrame", background=p["bg"])
        style.configure("TLabel", background=p["panel"], foreground=p["text"])
        style.configure("CanvasBg.TLabel", background=p["bg"], foreground=p["text"])
        style.configure("CardTitle.TLabel", background=p["panel"], foreground=p["text"],
                        font=(FONT_UI, 11, "bold"))
        style.configure("Muted.TLabel", background=p["panel"], foreground=p["muted"],
                        font=(FONT_UI, 9))
        style.configure("AccentText.TLabel", background=p["panel"], foreground=p["accent"],
                        font=(FONT_UI, 9))
        style.configure("TLabelFrame", background=p["panel"], foreground=p["text"],
                        bordercolor=p["line"], lightcolor=p["panel"], darkcolor=p["panel"],
                        relief="solid", borderwidth=1, padding=(8, 6))
        style.configure("TLabelframe", background=p["panel"], foreground=p["text"],
                        bordercolor=p["line"], lightcolor=p["panel"], darkcolor=p["panel"],
                        relief="solid", borderwidth=1, padding=(8, 6))
        for name in ("TLabelFrame.Label", "TLabelframe.Label"):
            style.configure(name, background=p["panel"], foreground=p["muted"],
                            font=(FONT_UI, 9, "bold"))
        style.configure("TCheckbutton", background=p["panel"], foreground=p["text"], padding=(1, 2))
        style.map("TCheckbutton", background=[("active", p["panel"])],
                  foreground=[("disabled", p["subtle_text"])])
        style.configure("TRadiobutton", background=p["panel"], foreground=p["text"])
        style.configure("TButton", background=p["panel"], foreground=p["text"], bordercolor=p["line"],
                        lightcolor=p["panel"], darkcolor=p["panel"], relief="flat", borderwidth=1,
                        padding=(9, 4), font=(FONT_UI, 10), focusthickness=0)
        style.map("TButton", background=[("pressed", p["accent_pressed"]), ("active", p["accent_soft"]),
                                       ("disabled", p["recessed"])],
                  foreground=[("pressed", "#FFFFFF"), ("active", p["accent"]), ("disabled", p["subtle_text"])])
        style.configure("Small.TButton", background=p["panel"], foreground=p["text"],
                        bordercolor=p["line"], padding=(6, 2), font=(FONT_UI, 9))
        style.map("Small.TButton", background=[("pressed", p["subtle"]), ("active", p["accent_soft"]),
                                             ("disabled", p["recessed"])],
                  foreground=[("active", p["accent"]), ("disabled", p["subtle_text"])])
        style.configure("Accent.TButton", background=p["accent"], foreground="#FFFFFF",
                        bordercolor=p["accent"], lightcolor=p["accent"], darkcolor=p["accent"],
                        relief="flat", font=(FONT_UI, 10, "bold"), padding=(12, 4))
        style.map("Accent.TButton", background=[("pressed", p["accent_pressed"]), ("active", p["accent_hover"]),
                                              ("disabled", p["line"])],
                  foreground=[("disabled", p["subtle_text"])])
        style.configure("AccentSmall.TButton", background=p["accent"], foreground="#FFFFFF",
                        bordercolor=p["accent"], relief="flat", font=(FONT_UI, 9, "bold"),
                        padding=(8, 2))
        style.map("AccentSmall.TButton", background=[("pressed", p["accent_pressed"]),
                                                   ("active", p["accent_hover"]),
                                                   ("disabled", p["line"])],
                  foreground=[("disabled", p["subtle_text"])])
        style.configure("Danger.TButton", background=p["danger_soft"], foreground=p["danger"],
                        bordercolor="#F3B8B2", lightcolor=p["danger_soft"], darkcolor=p["danger_soft"])
        style.map("Danger.TButton", background=[("active", "#FFD9D5")])
        style.configure("TEntry", fieldbackground=p["panel"], foreground=p["text"], bordercolor=p["line"],
                        lightcolor=p["line"], darkcolor=p["line"], insertcolor=p["accent"],
                        padding=(5, 3), borderwidth=1)
        style.map("TEntry", bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])])
        style.configure("TCombobox", fieldbackground=p["panel"], background=p["panel"],
                        foreground=p["text"], bordercolor=p["line"], lightcolor=p["line"],
                        darkcolor=p["line"], arrowcolor=p["accent"], padding=(5, 2), borderwidth=1)
        style.map("TCombobox", fieldbackground=[("readonly", p["panel"]), ("disabled", p["recessed"])],
                  foreground=[("disabled", p["subtle_text"])],
                  bordercolor=[("focus", p["accent"]), ("hover", p["line_strong"])])
        # Set Bonus+ (套装+) set affix row: show the orange affix text even while
        # the set slot is locked against manual replacement.
        set_plus_orange = p["rarity"][5]
        style.configure("SetPlus.TCombobox", fieldbackground=p["panel"],
                        background=p["panel"], foreground=set_plus_orange,
                        bordercolor=set_plus_orange, arrowcolor=set_plus_orange,
                        font=(FONT_UI, 10, "bold"))
        style.map("SetPlus.TCombobox",
                  fieldbackground=[("readonly", p["panel"]), ("disabled", "#FFF6EE")],
                  foreground=[("disabled", set_plus_orange), ("readonly", set_plus_orange),
                              ("!disabled", set_plus_orange)],
                  arrowcolor=[("disabled", set_plus_orange), ("!disabled", set_plus_orange)],
                  bordercolor=[("focus", set_plus_orange), ("hover", set_plus_orange)])
        style.configure("SetPlusBadge.TLabel", background=p["panel"],
                        foreground=set_plus_orange, font=(FONT_UI, 9, "bold"))
        style.configure("TNotebook", background=p["bg"], borderwidth=0, tabmargins=(10, 5, 0, 0))
        style.configure("TNotebook.Tab", background="#E5E9F1", foreground=p["muted"],
                        padding=(16, 5), font=(FONT_UI, 10), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", p["panel"]), ("active", p["accent_soft"])],
                  foreground=[("selected", p["accent"]), ("active", p["text"])],
                  font=[("selected", (FONT_UI, 10, "bold"))], expand=[("selected", (0, 1, 0, 0))])
        style.configure("Treeview", background=p["panel"], fieldbackground=p["panel"],
                        foreground=p["text"], bordercolor=p["line"], lightcolor=p["panel"],
                        darkcolor=p["panel"], borderwidth=0, rowheight=26, font=(FONT_UI, 9))
        style.configure("Treeview.Heading", background=p["recessed"], foreground=p["muted"],
                        relief="flat", font=(FONT_UI, 9, "bold"), padding=(5, 5), borderwidth=0)
        style.map("Treeview.Heading", background=[("active", p["accent_soft"])],
                  foreground=[("active", p["accent"])])
        style.map("Treeview", background=[("selected", p["accent_soft"])],
                  foreground=[("selected", p["text"])])
        style.configure("TScrollbar", troughcolor=p["bg"], background=p["line_strong"],
                        bordercolor=p["bg"], arrowcolor=p["muted"], relief="flat", width=11)
        style.map("TScrollbar", background=[("active", p["accent"])])
        style.configure("TSeparator", background=p["line"])
        style.configure("TPanedwindow", background=p["bg"], sashwidth=6, sashpad=2)
        style.configure("Sash", sashthickness=6)
        style.configure("TSpinbox", fieldbackground=p["panel"], background=p["panel"],
                        foreground=p["text"], bordercolor=p["line"], lightcolor=p["line"],
                        darkcolor=p["line"], padding=(4, 3))
    except Exception:  # noqa: BLE001 - 主题只是增强，不应阻止应用启动
        pass
