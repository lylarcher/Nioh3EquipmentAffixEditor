"""现代浅色桌面主题：Apple-Pro 风格中性底色、蓝色强调、清晰层次与中文字体。

纯标准库 ttk 样式，不引入第三方依赖。旧界面保留所有控件对象与行为，只在 App
启动时统一换肤；新增的仓库清理 / 图鉴页签直接使用这些 tokens。
"""

from __future__ import annotations

PALETTE = {
    "bg": "#F5F5F7", "panel": "#FFFFFF", "recessed": "#F2F2F5", "subtle": "#EBEBF0",
    "line": "#D9D9E0", "line_strong": "#C6C6CE", "text": "#1D1D1F", "muted": "#58585E",
    "subtle_text": "#6E6E73", "accent": "#0071E3", "accent_hover": "#0077ED",
    "accent_soft": "#E5F1FF", "accent_pressed": "#005BB5", "gold": "#9A6700",
    "gold_soft": "#FFF4D6", "success": "#248A3D", "success_soft": "#E8F7EC",
    "warning": "#B25000", "warning_soft": "#FFF0DD", "danger": "#D70015", "danger_soft": "#FFE9E7",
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
    import tkinter as tk
    from tkinter import ttk

    p = PALETTE
    # Windows' native ttk Combobox class binding changes the current value on
    # MouseWheel even when the dropdown is closed.  In an affix editor a stray
    # wheel tick over a slot would silently pick a different affix (and fire
    # <<ComboboxSelected>>).  Swallow wheel events at the class level so the
    # widget-level handlers installed by each scrolling column can still scroll
    # the page first; scrolling must never edit a value or preset slot.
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
        root.option_add("*Treeview*Font", (FONT_UI, 10))
    except Exception:  # noqa: BLE001
        pass
    style = ttk.Style(root)
    try:
        if "clam" in style.theme_names():
            style.theme_use("clam")
    except Exception:  # noqa: BLE001
        pass
    try:
        style.configure(".", font=(FONT_UI, 10), background=p["bg"], foreground=p["text"])
        style.configure("TFrame", background=p["bg"])
        style.configure("TLabel", background=p["bg"], foreground=p["text"])
        # 旧页签的 LabelFrame 内部大量使用普通 TFrame/TLabel（根底色）；让容器
        # 与子控件同底，避免出现白框里嵌一块块灰条的拼贴感。真正的白色卡片由
        # 仓库清理 / 图鉴 / 顶部横幅用 tk.Frame 单独绘制。
        style.configure("TLabelFrame", background=p["bg"], foreground=p["text"],
                        bordercolor=p["line"], lightcolor=p["bg"], darkcolor=p["bg"],
                        relief="solid", borderwidth=1, padding=(12, 10))
        style.configure("TLabelFrame.Label", background=p["bg"], foreground=p["accent"],
                        font=(FONT_UI, 10, "bold"))
        style.configure("TCheckbutton", background=p["bg"], foreground=p["text"], padding=(2, 3))
        style.map("TCheckbutton", background=[("active", p["bg"])], foreground=[("disabled", p["subtle_text"])])
        style.configure("TRadiobutton", background=p["bg"], foreground=p["text"])
        style.configure("TButton", background=p["panel"], foreground=p["text"], bordercolor=p["line"],
                        lightcolor=p["panel"], darkcolor=p["panel"], relief="flat", padding=(12, 6),
                        font=(FONT_UI, 10), focusthickness=0)
        style.map("TButton", background=[("pressed", p["accent_pressed"]), ("active", p["accent_soft"]), ("disabled", p["recessed"])],
                  foreground=[("pressed", "#FFFFFF"), ("active", p["accent"]), ("disabled", p["subtle_text"])])
        style.configure("Accent.TButton", background=p["accent"], foreground="#FFFFFF", bordercolor=p["accent"],
                        lightcolor=p["accent"], darkcolor=p["accent"], font=(FONT_UI, 10, "bold"), padding=(14, 7))
        style.map("Accent.TButton", background=[("pressed", p["accent_pressed"]), ("active", p["accent_hover"]), ("disabled", p["line"])],
                  foreground=[("disabled", p["subtle_text"])])
        style.configure("Danger.TButton", background=p["danger_soft"], foreground=p["danger"], bordercolor="#F3B8B2",
                        lightcolor=p["danger_soft"], darkcolor=p["danger_soft"])
        style.map("Danger.TButton", background=[("active", "#FFD9D5")])
        style.configure("TEntry", fieldbackground=p["panel"], foreground=p["text"], bordercolor=p["line"],
                        lightcolor=p["line"], darkcolor=p["line"], insertcolor=p["accent"], padding=(6, 5))
        style.map("TEntry", bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])])
        style.configure("TCombobox", fieldbackground=p["panel"], background=p["panel"], foreground=p["text"],
                        bordercolor=p["line"], lightcolor=p["line"], darkcolor=p["line"], arrowcolor=p["accent"],
                        padding=(6, 4))
        style.map("TCombobox", fieldbackground=[("readonly", p["panel"]), ("disabled", p["recessed"])],
                  foreground=[("disabled", p["subtle_text"])], bordercolor=[("focus", p["accent"])])
        style.configure("TNotebook", background=p["bg"], borderwidth=0, tabmargins=(10, 8, 0, 0))
        style.configure("TNotebook.Tab", background=p["recessed"], foreground=p["muted"], padding=(18, 9),
                        font=(FONT_UI, 10), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", p["panel"]), ("active", p["accent_soft"])],
                  foreground=[("selected", p["accent"]), ("active", p["text"])],
                  font=[("selected", (FONT_UI, 10, "bold"))], expand=[("selected", (0, 2, 0, 0))])
        style.configure("Treeview", background=p["panel"], fieldbackground=p["panel"], foreground=p["text"],
                        bordercolor=p["line"], lightcolor=p["line"], darkcolor=p["line"], rowheight=28,
                        font=(FONT_UI, 10))
        style.configure("Treeview.Heading", background=p["recessed"], foreground=p["muted"],
                        relief="flat", font=(FONT_UI, 9, "bold"), padding=(6, 7))
        style.map("Treeview.Heading", background=[("active", p["accent_soft"])], foreground=[("active", p["accent"])])
        style.map("Treeview", background=[("selected", p["accent_soft"])], foreground=[("selected", p["text"])])
        style.configure("TScrollbar", troughcolor=p["bg"], background=p["line_strong"], bordercolor=p["bg"],
                        arrowcolor=p["muted"], relief="flat", width=12)
        style.map("TScrollbar", background=[("active", p["accent"])])
        style.configure("TSeparator", background=p["line"])
        style.configure("TLabelframe", background=p["bg"])
        style.configure("TPanedwindow", background=p["bg"])
        style.configure("TSpinbox", fieldbackground=p["panel"], background=p["panel"], foreground=p["text"],
                        bordercolor=p["line"], lightcolor=p["line"], darkcolor=p["line"], padding=(4, 3))
    except Exception:  # noqa: BLE001 - 主题只是增强，不应阻止应用启动
        pass
