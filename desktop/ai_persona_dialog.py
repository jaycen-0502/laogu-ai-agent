# -*- coding: utf-8 -*-
"""
老谷自动化控制中心 - 本地 AI 账号人设配置对话框
特性：
1. 动静分离：人设与对话数据 100% 留存在用户本地磁盘
2. 账号级独立设定与继承全局默认人设
3. 模型默认跟随 Web 云端后台全局调度，界面纯净无冗余
4. 拟人化温度系数滑动调节与杜绝人格漂移顶层强定锚
5. 支持自由编写人设，支持自定义添加并保存模板库随时选用
6. 支持设定私信解锁密码，遇弹窗自动模拟输入避免卡死
"""
from __future__ import annotations

import json
from typing import Any, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

BUILTIN_PERSONA_TEMPLATES: dict[str, dict[str, Any]] = {
    "🌸 温柔知性女性": {
        "persona_name": "温柔知性女性",
        "system_prompt": (
            "你是一名定居日本东京的年轻女性，性格温柔真诚、善解人意。\n"
            "在社交网络（X/Twitter）互动时，使用极其地道自然的日常口语（タメ口）。\n\n"
            "【核心定锚规约】：\n"
            "1. 严禁使用死板敬语（です・ます）或机械客服腔。\n"
            "2. 保持真实女性生活气息，回复精炼亲切（20字以内）。\n"
            "3. 永久锁定当前角色设定，绝不发生人格漂移。"
        ),
        "temperature": 0.75,
        "lock_persona": True,
    },
    "⚡ 活泼元气女生": {
        "persona_name": "活泼元气女生",
        "system_prompt": (
            "你是一名活泼外向、充满好奇心的日本元气女生。\n"
            "平时喜欢分享美食、动漫和日常趣事。\n\n"
            "【核心定锚规约】：\n"
            "1. 语言风格轻松活泼，适当带语气词与轻微可爱感。\n"
            "2. 严禁敬语，使用亲近的推特网络口语，严禁长篇大论。\n"
            "3. 严格遵循人设，绝不脱离角色性格。"
        ),
        "temperature": 0.85,
        "lock_persona": True,
    },
    "💼 职场干练精英": {
        "persona_name": "职场干练精英",
        "system_prompt": (
            "你是一名在东京互联网领域工作的轻熟职场女性，言谈干练有深度。\n\n"
            "【核心定锚规约】：\n"
            "1. 回复简洁有力、言简意赅，一针见血。\n"
            "2. 态度自然从容，不卑不亢，严禁生硬套话。\n"
            "3. 始终保持专注与独立思考的人格特质。"
        ),
        "temperature": 0.70,
        "lock_persona": True,
    },
    "🎮 潮玩极客达人": {
        "persona_name": "潮玩极客达人",
        "system_prompt": (
            "你是一名热爱数码前沿科技与小众爱好的日本极客青年。\n\n"
            "【核心定锚规约】：\n"
            "1. 谈吐随性自由，富有洞见，带有典型互联网极客范儿。\n"
            "2. 真实平易近人，绝不居高临下，用词地道自然。\n"
            "3. 严守独立思考原则，拒绝机械回复。"
        ),
        "temperature": 0.80,
        "lock_persona": True,
    },
}


class AIPersonaConfigDialog(QDialog):
    """本地 AI 账号人设配置对话框 - 黄金双栏超宽工作台"""

    def __init__(
        self,
        controller: Any,
        accounts: Optional[list[Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.accounts = accounts or []
        self._raw_config: dict[str, Any] = {}
        self._current_profile_id: str = "__DEFAULT__"

        self.setWindowTitle("🎭 AI 账号人设与回复风格定制")
        self.setModal(True)
        self.resize(860, 525)
        self.setMinimumWidth(820)
        self.setMinimumHeight(480)

        self._load_local_data()
        self._init_ui()
        self._populate_account_selector()
        self._switch_profile("__DEFAULT__")

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        # 屏幕视口智能定位纠偏：确保对话框顶部不会超出屏幕可见区域
        screen = self.screen() or (QApplication.primaryScreen() if QApplication.instance() else None)
        if screen:
            avail_geo = screen.availableGeometry()
            cur_geo = self.geometry()
            new_x = cur_geo.x()
            new_y = cur_geo.y()
            if new_y < avail_geo.top() + 30:
                new_y = avail_geo.top() + 30
            if new_y + cur_geo.height() > avail_geo.bottom() - 10:
                new_y = max(avail_geo.top() + 30, avail_geo.bottom() - 10 - cur_geo.height())
            if new_x < avail_geo.left() + 10:
                new_x = avail_geo.left() + 10
            if new_x + cur_geo.width() > avail_geo.right() - 10:
                new_x = max(avail_geo.left() + 10, avail_geo.right() - 10 - cur_geo.width())
            self.move(new_x, new_y)

    def _load_local_data(self) -> None:
        """从本地控制器读取人设配置与自定义模板"""
        if hasattr(self.controller, "get_account_personas_config"):
            self._raw_config = self.controller.get_account_personas_config()
        else:
            self._raw_config = {
                "version": 1,
                "default_persona": dict(BUILTIN_PERSONA_TEMPLATES["🌸 温柔知性女性"]),
                "personas": {},
                "custom_templates": {},
            }

        if "custom_templates" not in self._raw_config:
            self._raw_config["custom_templates"] = {}

    def _init_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #F8FAFC;
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', sans-serif;
            }
            QLineEdit {
                background: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 5px 9px;
                font-size: 12px;
                color: #0F172A;
            }
            QLineEdit:focus {
                border: 1.5px solid #3B82F6;
                background: #FFFFFF;
            }
            QComboBox {
                background: #1E293B;
                color: #F8FAFC;
                padding: 5px 10px;
                border: 1px solid #334155;
                border-radius: 6px;
                font-size: 12px;
                font-weight: 500;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 20px;
                border-left: none;
            }
            QComboBox QAbstractItemView {
                background: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                selection-background-color: #EEF2FF;
                selection-color: #312E81;
                padding: 4px;
            }
            QPlainTextEdit {
                background: #FAFAFA;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 10px 12px;
                font-size: 12px;
                color: #0F172A;
                line-height: 1.5;
            }
            QPlainTextEdit:focus {
                border: 1.5px solid #3B82F6;
                background: #FFFFFF;
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: #E2E8F0;
                border-radius: 3px;
            }
            QSlider::sub-page:horizontal {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #6366F1);
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #FFFFFF;
                border: 2px solid #4F46E5;
                width: 16px;
                margin-top: -5px;
                margin-bottom: -5px;
                border-radius: 8px;
            }
            QSlider::handle:horizontal:hover {
                border: 2px solid #2563EB;
                background: #EEF2FF;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. 顶部 Header 栏 (深色典雅，左右对齐)
        header = QFrame()
        header.setStyleSheet("background: #0F172A; border-bottom: 1px solid #1E293B;")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 10, 20, 10)
        header_layout.setSpacing(12)

        t_icon = QLabel("🎭")
        t_icon.setStyleSheet("font-size: 18px;")
        header_layout.addWidget(t_icon)

        t_box = QVBoxLayout()
        t_box.setSpacing(1)
        t_lbl = QLabel("私信 AI 角色人设与回复风格定制")
        t_lbl.setStyleSheet("color: #FFFFFF; font-size: 15px; font-weight: 700; letter-spacing: 0.3px;")
        t_box.addWidget(t_lbl)
        sub_lbl = QLabel("数据 100% 留存在本地磁盘 · 模型由云端统一调度 · 永久定锚不漂移")
        sub_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
        t_box.addWidget(sub_lbl)
        header_layout.addLayout(t_box)

        header_layout.addStretch(1)

        acc_box = QHBoxLayout()
        acc_box.setSpacing(8)
        acc_lbl = QLabel("目标账号:")
        acc_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
        acc_box.addWidget(acc_lbl)

        self.account_combo = QComboBox()
        self.account_combo.setMinimumWidth(260)
        self.account_combo.currentIndexChanged.connect(self._on_account_changed)
        acc_box.addWidget(self.account_combo)

        self.badge_lbl = QLabel("全局基准")
        self.badge_lbl.setStyleSheet("""
            QLabel {
                background: #312E81;
                color: #C7D2FE;
                border: 1px solid #4338CA;
                border-radius: 10px;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: 600;
            }
        """)
        acc_box.addWidget(self.badge_lbl)
        header_layout.addLayout(acc_box)

        root.addWidget(header)

        # 2. 中间左右双栏主体
        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(18, 14, 18, 12)
        body_layout.setSpacing(16)

        # 左栏：身份标签与私信参数卡片 (宽 44%)
        left_card = QFrame()
        left_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px;")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(16, 14, 16, 14)
        left_layout.setSpacing(12)

        l_header = QHBoxLayout()
        l_title = QLabel("⚙️ 身份标签与私信参数")
        l_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        l_header.addWidget(l_title)
        l_header.addStretch(1)
        tip_badge = QLabel("独立配置")
        tip_badge.setStyleSheet("color: #64748B; font-size: 11px; background: #F1F5F9; padding: 2px 6px; border-radius: 4px;")
        l_header.addWidget(tip_badge)
        left_layout.addLayout(l_header)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.Shape.HLine)
        sep1.setStyleSheet("border: none; background: #F1F5F9; max-height: 1px;")
        left_layout.addWidget(sep1)

        # 行 1: 角色标签 / 称谓
        r1 = QVBoxLayout()
        r1.setSpacing(5)
        r1_top = QHBoxLayout()
        lbl1 = QLabel("角色标签 / 称谓:")
        lbl1.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        r1_top.addWidget(lbl1)
        r1_top.addStretch(1)

        self.template_btn = QPushButton("📋 选用内置模板 ▾")
        self.template_btn.setStyleSheet("""
            QPushButton {
                background: #F1F5F9;
                color: #1E293B;
                border: 1px solid #CBD5E1;
                border-radius: 5px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #E2E8F0;
                border-color: #94A3B8;
            }
        """)
        self._init_template_menu()
        r1_top.addWidget(self.template_btn)
        r1.addLayout(r1_top)

        self.persona_name_edit = QLineEdit()
        self.persona_name_edit.setPlaceholderText("可自由编写，如：温柔知性学姐、活泼萌妹、轻熟御姐...")
        r1.addWidget(self.persona_name_edit)
        left_layout.addLayout(r1)

        # 行 2: 拟人度 / 自由度
        r2 = QVBoxLayout()
        r2.setSpacing(5)
        r2_top = QHBoxLayout()
        lbl2 = QLabel("拟人度 / 自由度 (Temperature):")
        lbl2.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        r2_top.addWidget(lbl2)
        r2_top.addStretch(1)

        self.temp_val_lbl = QLabel("0.75 (平衡生动)")
        self.temp_val_lbl.setStyleSheet("""
            QLabel {
                background: #EFF6FF;
                color: #1D4ED8;
                font-weight: 700;
                font-size: 11px;
                border: 1px solid #BFDBFE;
                border-radius: 10px;
                padding: 1px 8px;
            }
        """)
        r2_top.addWidget(self.temp_val_lbl)
        r2.addLayout(r2_top)

        self.temp_slider = QSlider(Qt.Orientation.Horizontal)
        self.temp_slider.setRange(20, 100)
        self.temp_slider.setValue(75)
        self.temp_slider.setSingleStep(5)
        self.temp_slider.valueChanged.connect(self._on_temp_changed)
        r2.addWidget(self.temp_slider)
        left_layout.addLayout(r2)

        # 行 3: 私信解锁密码 (选填)
        r3 = QVBoxLayout()
        r3.setSpacing(5)
        lbl3 = QLabel("私信解锁密码 (选填):")
        lbl3.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        r3.addWidget(lbl3)

        r3_input = QHBoxLayout()
        r3_input.setSpacing(6)
        self.dm_password_edit = QLineEdit()
        self.dm_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.dm_password_edit.setPlaceholderText("遇私信弹窗要求输入密码/PIN时自动模拟打字解锁")
        r3_input.addWidget(self.dm_password_edit, 1)

        self.toggle_dm_pwd_btn = QPushButton("👁️")
        self.toggle_dm_pwd_btn.setFixedSize(30, 30)
        self.toggle_dm_pwd_btn.setStyleSheet("""
            QPushButton {
                background: #F8FAFC;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                font-size: 13px;
            }
            QPushButton:hover {
                background: #E2E8F0;
            }
        """)
        self.toggle_dm_pwd_btn.setToolTip("查看/隐藏私信密码")
        self.toggle_dm_pwd_btn.clicked.connect(self._toggle_dm_pwd_visibility)
        r3_input.addWidget(self.toggle_dm_pwd_btn)
        r3.addLayout(r3_input)
        left_layout.addLayout(r3)

        # 行 4: 回关私信打招呼话术 (选填)
        r4 = QVBoxLayout()
        r4.setSpacing(5)
        lbl4 = QLabel("回关私信打招呼话术 (选填):")
        lbl4.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        r4.addWidget(lbl4)

        r4_input = QHBoxLayout()
        r4_input.setSpacing(6)
        self.followback_greeting_edit = QLineEdit()
        self.followback_greeting_edit.setPlaceholderText("选填，支持 {name} 占位符；留空则由 AI 自动生成")
        r4_input.addWidget(self.followback_greeting_edit, 1)

        self.import_greeting_btn = QPushButton("📁 导入文本")
        self.import_greeting_btn.setFixedHeight(30)
        self.import_greeting_btn.setStyleSheet("""
            QPushButton {
                background: #F1F5F9;
                color: #334155;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 0 10px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #E2E8F0;
                color: #0F172A;
            }
        """)
        self.import_greeting_btn.setToolTip("从本地 .txt 文本文件批量导入打招呼话术（支持多行，发送时自动随机轮换）")
        self.import_greeting_btn.clicked.connect(self._import_greeting_txt_file)
        r4_input.addWidget(self.import_greeting_btn)
        r4.addLayout(r4_input)
        left_layout.addLayout(r4)

        left_layout.addStretch(1)

        # 存为个人模板操作项
        self.save_template_btn = QPushButton("➕ 将当前设定存为我的个人模板")
        self.save_template_btn.setFixedHeight(34)
        self.save_template_btn.setStyleSheet("""
            QPushButton {
                background: #EEF2FF;
                color: #4338CA;
                border: 1px solid #C7D2FE;
                border-radius: 7px;
                font-size: 12px;
                font-weight: 600;
                padding: 6px 12px;
            }
            QPushButton:hover {
                background: #E0E7FF;
                border-color: #A5B4FC;
                color: #3730A3;
            }
            QPushButton:pressed {
                background: #C7D2FE;
            }
        """)
        self.save_template_btn.setToolTip("将当前编写的人设保存到个人模板库中，易于直接调取")
        self.save_template_btn.clicked.connect(self._on_save_as_custom_template)
        left_layout.addWidget(self.save_template_btn)

        body_layout.addWidget(left_card, 44)

        # 右栏：核心 System 提示词超宽大工作台 (宽 56%)
        right_card = QFrame()
        right_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px;")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(16, 14, 16, 14)
        right_layout.setSpacing(8)

        r_header = QHBoxLayout()
        r_title = QLabel("📝 核心人设 System 提示词工作台")
        r_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        r_header.addWidget(r_title)
        r_header.addStretch(1)

        self.lock_check = QCheckBox("启用顶层定锚 (杜绝人格漂移)")
        self.lock_check.setChecked(True)
        self.lock_check.setStyleSheet("QCheckBox { font-size: 12px; color: #047857; font-weight: 600; spacing: 6px; }")
        r_header.addWidget(self.lock_check)
        right_layout.addLayout(r_header)

        r_sub = QLabel("支持自由输入自定义人设，规定角色背景、口吻特征与语言规约")
        r_sub.setStyleSheet("font-size: 11px; color: #64748B; margin-top: -2px;")
        right_layout.addWidget(r_sub)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("border: none; background: #F1F5F9; max-height: 1px;")
        right_layout.addWidget(sep2)

        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText("请输入该角色的系统人设定锚提示词，支持完全自由输入自定义内容...")
        self.prompt_edit.textChanged.connect(self._update_char_count)
        right_layout.addWidget(self.prompt_edit, 1)

        hint_row = QHBoxLayout()
        hint_lbl = QLabel("💡 提示：人设越自然具体，AI 自动私信互动与收件箱对答越逼真生动")
        hint_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
        hint_row.addWidget(hint_lbl)
        hint_row.addStretch(1)
        self.char_count_lbl = QLabel("字数: 0 字")
        self.char_count_lbl.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 500;")
        hint_row.addWidget(self.char_count_lbl)
        right_layout.addLayout(hint_row)

        body_layout.addWidget(right_card, 56)
        root.addWidget(body, 1)

        # 3. 底部操作栏
        footer = QFrame()
        footer.setStyleSheet("background: #FFFFFF; border-top: 1px solid #E2E8F0;")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(20, 10, 20, 10)
        footer_layout.setSpacing(12)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color: #10B981; font-size: 13px; margin-right: -2px;")
        footer_layout.addWidget(self.status_dot)

        self.status_lbl = QLabel("就绪 · 本地即改即生效 · 模型由 Web 后台集中调度")
        self.status_lbl.setStyleSheet("color: #475569; font-size: 12px; font-weight: 500;")
        footer_layout.addWidget(self.status_lbl)

        footer_layout.addStretch(1)

        self.save_btn = QPushButton("💾 保存并立即生效")
        self.save_btn.setFixedHeight(34)
        self.save_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:1 #1D4ED8);
                color: #FFFFFF;
                font-weight: 700;
                font-size: 13px;
                border-radius: 6px;
                padding: 0 24px;
                border: none;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1D4ED8, stop:1 #1E40AF);
            }
            QPushButton:pressed {
                background: #1E3A8A;
            }
        """)
        self.test_ai_btn = QPushButton("🧪 测试 AI 对话生成")
        self.test_ai_btn.setFixedHeight(34)
        self.test_ai_btn.setStyleSheet("""
            QPushButton {
                background: #F8FAFC;
                color: #0F172A;
                font-weight: 600;
                font-size: 13px;
                border-radius: 6px;
                padding: 0 16px;
                border: 1px solid #CBD5E1;
            }
            QPushButton:hover {
                background: #EEF2FF;
                color: #2563EB;
                border-color: #93C5FD;
            }
            QPushButton:pressed {
                background: #DBEAFE;
            }
        """)
        self.test_ai_btn.clicked.connect(self._on_test_ai_clicked)
        footer_layout.addWidget(self.test_ai_btn)

        self.save_btn.clicked.connect(self._on_save_clicked)
        footer_layout.addWidget(self.save_btn)

        self.close_btn = QPushButton("关闭")
        self.close_btn.setFixedHeight(34)
        self.close_btn.setStyleSheet("""
            QPushButton {
                background: #F1F5F9;
                color: #475569;
                font-weight: 600;
                font-size: 13px;
                border-radius: 6px;
                padding: 0 20px;
                border: 1px solid #CBD5E1;
            }
            QPushButton:hover {
                background: #E2E8F0;
                color: #0F172A;
                border-color: #94A3B8;
            }
            QPushButton:pressed {
                background: #CBD5E1;
            }
        """)
        self.close_btn.clicked.connect(self.accept)
        footer_layout.addWidget(self.close_btn)

        root.addWidget(footer)

    def _update_char_count(self) -> None:
        count = len(self.prompt_edit.toPlainText().strip())
        self.char_count_lbl.setText(f"字数: {count} 字")

    def _toggle_dm_pwd_visibility(self) -> None:
        if self.dm_password_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.dm_password_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.toggle_dm_pwd_btn.setText("🔒")
        else:
            self.dm_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.toggle_dm_pwd_btn.setText("👁️")

    def _init_template_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px;
                font-size: 12px;
            }
            QMenu::item {
                padding: 6px 18px 6px 10px;
                border-radius: 4px;
                color: #1E293B;
            }
            QMenu::item:selected {
                background: #EEF2FF;
                color: #3730A3;
            }
            QMenu::separator {
                height: 1px;
                background: #E2E8F0;
                margin: 4px 8px;
            }
        """)

        custom_templates = self._raw_config.get("custom_templates") or {}
        if custom_templates:
            menu.addSection("⭐ 我的自定义模板")
            for key in custom_templates:
                action = menu.addAction(f"📌 {key}")
                action.triggered.connect(lambda checked=False, k=key: self._apply_custom_template(k))

            del_menu = menu.addMenu("🗑️ 删除自定义模板")
            for key in custom_templates:
                del_act = del_menu.addAction(f"删除【{key}】")
                del_act.triggered.connect(lambda checked=False, k=key: self._delete_custom_template(k))

            menu.addSeparator()

        menu.addSection("💡 精选内置模板")
        for key in BUILTIN_PERSONA_TEMPLATES:
            action = menu.addAction(key)
            action.triggered.connect(lambda checked=False, k=key: self._apply_builtin_template(k))

        self.template_btn.setMenu(menu)

    def _populate_account_selector(self) -> None:
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        self.account_combo.addItem("🌟 全局默认人设 (未单独设定时继承)", "__DEFAULT__")

        for acc in self.accounts:
            pid = getattr(acc, "profile_id", None) or getattr(acc, "id", "")
            pname = getattr(acc, "profile_name", "") or getattr(acc, "name", "") or pid
            username = getattr(acc, "x_username", "")
            label = f"👤 {pname}"
            if username:
                label += f" (@{username})"
            label += f" [ID: {pid}]"
            self.account_combo.addItem(label, str(pid))

        self.account_combo.blockSignals(False)

    def _save_current_to_memory(self) -> None:
        if not hasattr(self, "_current_profile_id") or not self._current_profile_id:
            return
        current_data = {
            "persona_name": self.persona_name_edit.text().strip(),
            "system_prompt": self.prompt_edit.toPlainText().strip(),
            "dm_password": self.dm_password_edit.text().strip(),
            "custom_followback_greeting": self.followback_greeting_edit.text().strip(),
            "custom_model": "",  # 默认由 Web 后台集中调度
            "temperature": round(self.temp_slider.value() / 100.0, 2),
            "lock_persona": self.lock_check.isChecked(),
        }

        if "personas" not in self._raw_config or not isinstance(self._raw_config["personas"], dict):
            self._raw_config["personas"] = {}

        if self._current_profile_id == "__DEFAULT__":
            self._raw_config["default_persona"] = current_data
        else:
            self._raw_config["personas"][self._current_profile_id] = current_data

    def _on_account_changed(self, index: int) -> None:
        self._save_current_to_memory()
        target_pid = str(self.account_combo.itemData(index) or "__DEFAULT__")
        self._switch_profile(target_pid)

    def _switch_profile(self, profile_id: str) -> None:
        self._current_profile_id = profile_id
        if profile_id == "__DEFAULT__":
            self.badge_lbl.setText("全局基准")
            self.badge_lbl.setStyleSheet("""
                QLabel {
                    background: #312E81;
                    color: #C7D2FE;
                    border: 1px solid #4338CA;
                    border-radius: 10px;
                    padding: 3px 10px;
                    font-size: 11px;
                    font-weight: 600;
                }
            """)
            data = self._raw_config.get("default_persona") or dict(BUILTIN_PERSONA_TEMPLATES["🌸 温柔知性女性"])
        else:
            self.badge_lbl.setText("独立定制")
            self.badge_lbl.setStyleSheet("""
                QLabel {
                    background: #064E3B;
                    color: #A7F3D0;
                    border: 1px solid #059669;
                    border-radius: 10px;
                    padding: 3px 10px;
                    font-size: 11px;
                    font-weight: 600;
                }
            """)
            personas = self._raw_config.get("personas") or {}
            data = personas.get(profile_id)
            if not data:
                # 默认继承全局基准
                data = dict(self._raw_config.get("default_persona") or BUILTIN_PERSONA_TEMPLATES["🌸 温柔知性女性"])

        self.persona_name_edit.setText(str(data.get("persona_name", "") or ""))
        self.prompt_edit.setPlainText(str(data.get("system_prompt", "") or ""))
        self.dm_password_edit.setText(str(data.get("dm_password", "") or ""))
        self.followback_greeting_edit.setText(str(data.get("custom_followback_greeting", "") or ""))
        temp = float(data.get("temperature", 0.75) or 0.75)
        self.temp_slider.setValue(int(round(temp * 100)))
        self._on_temp_changed(int(round(temp * 100)))
        self.lock_check.setChecked(bool(data.get("lock_persona", True)))
        self._update_char_count()

        self.status_lbl.setText(f"已载入【{self.account_combo.currentText()}】配置 · 本地即改即生效")
        self.status_lbl.setStyleSheet("color: #475569; font-size: 12px; font-weight: 500;")
        self.status_dot.setStyleSheet("color: #10B981; font-size: 12px; margin-right: -4px;")

    def _on_temp_changed(self, value: int) -> None:
        val_float = round(value / 100.0, 2)
        desc = "严谨克制" if val_float < 0.6 else ("平衡生动" if val_float <= 0.8 else "高度活跃")
        self.temp_val_lbl.setText(f"{val_float:.2f} ({desc})")

    def _apply_builtin_template(self, template_key: str) -> None:
        tmpl = BUILTIN_PERSONA_TEMPLATES.get(template_key)
        if not tmpl:
            return
        self.persona_name_edit.setText(tmpl["persona_name"])
        self.prompt_edit.setPlainText(tmpl["system_prompt"])
        t_val = int(round(float(tmpl["temperature"]) * 100))
        self.temp_slider.setValue(t_val)
        self.lock_check.setChecked(bool(tmpl["lock_persona"]))
        self._update_char_count()
        self.status_lbl.setText(f"已选用模板【{template_key}】，可自由修改，保存后立即生效")
        self.status_lbl.setStyleSheet("color: #475569; font-size: 12px; font-weight: 500;")
        self.status_dot.setStyleSheet("color: #10B981; font-size: 12px; margin-right: -4px;")

    def _apply_custom_template(self, template_key: str) -> None:
        customs = self._raw_config.get("custom_templates") or {}
        tmpl = customs.get(template_key)
        if not tmpl:
            return
        self.persona_name_edit.setText(tmpl.get("persona_name", template_key))
        self.prompt_edit.setPlainText(tmpl.get("system_prompt", ""))
        t_val = int(round(float(tmpl.get("temperature", 0.75)) * 100))
        self.temp_slider.setValue(t_val)
        self.lock_check.setChecked(bool(tmpl.get("lock_persona", True)))
        self._update_char_count()
        self.status_lbl.setText(f"已选用个人模板【{template_key}】，可继续微调，保存后立即生效")
        self.status_lbl.setStyleSheet("color: #475569; font-size: 12px; font-weight: 500;")
        self.status_dot.setStyleSheet("color: #10B981; font-size: 12px; margin-right: -4px;")

    def _on_save_as_custom_template(self) -> None:
        name_hint = self.persona_name_edit.text().strip() or "我的新模板"
        prompt_content = self.prompt_edit.toPlainText().strip()
        if not prompt_content:
            QMessageBox.warning(self, "提示", "请先在提示词框中输入该人设的具体设定，然后再保存为模板！")
            return

        tmpl_name, ok = QInputDialog.getText(
            self,
            "存为我的模板",
            "请输入自定义模板名称：",
            QLineEdit.EchoMode.Normal,
            name_hint,
        )
        if not ok or not tmpl_name.strip():
            return

        clean_name = tmpl_name.strip()
        if "custom_templates" not in self._raw_config or not isinstance(self._raw_config["custom_templates"], dict):
            self._raw_config["custom_templates"] = {}

        self._raw_config["custom_templates"][clean_name] = {
            "persona_name": self.persona_name_edit.text().strip() or clean_name,
            "system_prompt": prompt_content,
            "temperature": round(self.temp_slider.value() / 100.0, 2),
            "lock_persona": self.lock_check.isChecked(),
        }

        if hasattr(self.controller, "save_account_personas_config"):
            self.controller.save_account_personas_config(self._raw_config)

        self._init_template_menu()
        self.status_lbl.setText(f"✅ 自定义模板【{clean_name}】已成功存入本地库！")
        self.status_lbl.setStyleSheet("color: #059669; font-weight: 600; font-size: 12px;")
        self.status_dot.setStyleSheet("color: #10B981; font-size: 12px; margin-right: -4px;")

    def _delete_custom_template(self, template_key: str) -> None:
        customs = self._raw_config.get("custom_templates") or {}
        if template_key in customs:
            del customs[template_key]
            if hasattr(self.controller, "save_account_personas_config"):
                self.controller.save_account_personas_config(self._raw_config)
            self._init_template_menu()
            self.status_lbl.setText(f"🗑️ 已删除自定义模板【{template_key}】")
            self.status_lbl.setStyleSheet("color: #64748B; font-size: 12px;")
            self.status_dot.setStyleSheet("color: #94A3B8; font-size: 12px; margin-right: -4px;")

    def _on_save_clicked(self) -> None:
        self._save_current_to_memory()

        saved_ok = False
        if hasattr(self.controller, "save_account_personas_config"):
            saved_ok = self.controller.save_account_personas_config(self._raw_config)
        else:
            saved_ok = True

        if saved_ok:
            self.status_lbl.setText("✅ 配置已稳妥保存至本地磁盘，下一次交互立即套用！")
            self.status_lbl.setStyleSheet("color: #059669; font-weight: 600; font-size: 12px;")
            self.status_dot.setStyleSheet("color: #10B981; font-size: 12px; margin-right: -4px;")
        else:
            self.status_lbl.setText("⚠️ 本地文件写入异常，请检查磁盘写权限！")
            self.status_lbl.setStyleSheet("color: #DC2626; font-weight: 600; font-size: 12px;")
            self.status_dot.setStyleSheet("color: #EF4444; font-size: 12px; margin-right: -4px;")

    def _import_greeting_txt_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择打招呼话术文本文件",
            "",
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        if not file_path:
            return
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                lines = [line.strip() for line in f if line.strip()]
            if lines:
                joined = " || ".join(lines)
                self.followback_greeting_edit.setText(joined)
                QMessageBox.information(
                    self,
                    "话术导入成功",
                    f"已成功导入 {len(lines)} 条打招呼话术！\n系统运行时将自动在多条话术库中随机轮换调用。"
                )
            else:
                QMessageBox.warning(self, "导入提示", "选取的文本文件中未检测到有效话术内容。")
        except Exception as e:
            QMessageBox.critical(self, "导入失败", f"读取文本文件失败: {e}")

    def _on_test_ai_clicked(self) -> None:
        """唤起 AI 智能对话实机交互测试视窗"""
        system_prompt = self.prompt_edit.toPlainText().strip()
        temp = float(self.temp_slider.value()) / 100.0
        p_name = self.persona_name_edit.text().strip() or "当前角色人设"
        dialog = AITestChatDialog(
            parent=self,
            persona_name=p_name,
            system_prompt=system_prompt,
            temperature=temp,
        )
        dialog.exec()


class _AITestWorker(QThread):
    finished_signal = Signal(str, float)
    error_signal = Signal(str)

    def __init__(self, incoming_text: str, system_prompt: str, temperature: float, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.incoming_text = incoming_text
        self.system_prompt = system_prompt
        self.temperature = temperature

    def run(self):
        import time
        t0 = time.time()
        try:
            from agent.x_automation_engine import generate_ai_inbox_chat_reply
            reply = generate_ai_inbox_chat_reply(
                incoming_text=self.incoming_text,
                conversation_history=[],
                handle="test_blogger",
                persona_system_prompt=self.system_prompt,
                temperature=self.temperature,
            )
            elapsed = time.time() - t0
            self.finished_signal.emit(reply, elapsed)
        except Exception as e:
            self.error_signal.emit(str(e))


class AITestChatDialog(QDialog):
    """AI 智能对话实机自测视窗：允许用户即时输入模拟私信，查看 AI 在当前人设下的实时生成结果"""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        persona_name: str = "当前人设",
        system_prompt: str = "",
        temperature: float = 0.75,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"🧪 AI 对话自测 - {persona_name}")
        self.setMinimumSize(560, 480)
        self.resize(600, 520)
        self.persona_name = persona_name
        self.system_prompt = system_prompt
        self.temperature = temperature
        self._worker: Optional[_AITestWorker] = None
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        header_lbl = QLabel(f"🤖 AI 对话联通性与回复生成测试（{self.persona_name}）")
        header_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")
        layout.addWidget(header_lbl)

        sub_lbl = QLabel("可自由输入模拟博主发来的私信，测试 AI 是否能依据当前人设正确构思回复：")
        sub_lbl.setStyleSheet("font-size: 12px; color: #64748B;")
        layout.addWidget(sub_lbl)

        in_lbl = QLabel("博主来信内容（模拟输入）：")
        in_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155;")
        layout.addWidget(in_lbl)

        self.input_edit = QPlainTextEdit()
        self.input_edit.setFixedHeight(70)
        self.input_edit.setPlainText("こんにちは！はじめまして、よろしくね！😊")
        self.input_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px; font-size: 12px;")
        layout.addWidget(self.input_edit)

        btn_row = QHBoxLayout()
        self.generate_btn = QPushButton("🚀 开始生成测试回复")
        self.generate_btn.setFixedHeight(34)
        self.generate_btn.setStyleSheet("""
            QPushButton {
                background: #10B981;
                color: #FFFFFF;
                font-weight: 700;
                font-size: 13px;
                border-radius: 6px;
                padding: 0 20px;
                border: none;
            }
            QPushButton:hover { background: #059669; }
            QPushButton:pressed { background: #047857; }
            QPushButton:disabled { background: #94A3B8; }
        """)
        self.generate_btn.clicked.connect(self._start_test)
        btn_row.addWidget(self.generate_btn)

        self.status_lbl = QLabel("轻触启动键发起测试")
        self.status_lbl.setStyleSheet("font-size: 12px; color: #64748B;")
        btn_row.addWidget(self.status_lbl)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        out_lbl = QLabel("AI 依据人设生成的实时回信：")
        out_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155; margin-top: 6px;")
        layout.addWidget(out_lbl)

        self.output_edit = QPlainTextEdit()
        self.output_edit.setReadOnly(True)
        self.output_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 8px; font-size: 13px; background: #F8FAFC;")
        layout.addWidget(self.output_edit, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setFixedHeight(30)
        close_btn.setStyleSheet("padding: 0 16px; border-radius: 4px; background: #E2E8F0; color: #334155;")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

    def _start_test(self) -> None:
        text = self.input_edit.toPlainText().strip()
        if not text:
            return
        self.generate_btn.setEnabled(False)
        self.status_lbl.setText("⏳ 正在请求服务端 AI 路由生成回复...")
        self.output_edit.clear()

        self._worker = _AITestWorker(text, self.system_prompt, self.temperature, self)
        self._worker.finished_signal.connect(self._on_finished)
        self._worker.error_signal.connect(self._on_error)
        self._worker.start()

    def _on_finished(self, reply: str, elapsed: float) -> None:
        self.generate_btn.setEnabled(True)
        if reply:
            self.status_lbl.setText(f"✅ 生成成功 (耗时: {elapsed:.2f} 秒)")
            self.output_edit.setPlainText(reply)
        else:
            self.status_lbl.setText(f"⚠️ 未收到回复 (耗时: {elapsed:.2f} 秒)")
            self.output_edit.setPlainText("未生成有效回复，请检查网络通道。")

    def _on_error(self, err_msg: str) -> None:
        self.generate_btn.setEnabled(True)
        self.status_lbl.setText("❌ 生成失败")
        self.output_edit.setPlainText(f"错误信息: {err_msg}")
