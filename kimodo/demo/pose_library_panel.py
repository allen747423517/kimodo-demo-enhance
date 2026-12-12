# SPDX-License-Identifier: Apache-2.0
"""动作库在 Kimodo 右侧面板里的入口（原生 viser 控件，作为网页网格的兜底通道）。

ui.py 只负责调用本模块的 build()，所有逻辑留在这里，便于官方升级后重新打补丁。
面板本身由 ui.py 放进独立的「动作库」标签页，这里不再自建折叠组。
"""

from __future__ import annotations

HTML_MINI = """<div style="font-size:12px;line-height:1.7">
<b>动作库</b>　<a href="{url}" target="_blank" style="color:#58b0ff">↗ 打开网格窗口</a><br>
<span style="color:#9aa1ac">库：{root}</span>
</div>"""


def build(client, demo, model_name=""):
    import kimodo.demo.pose_library as pl

    pl.ensure_layout()
    port = pl.start_server()
    url = pl.page_url(port, client.client_id)
    root_txt = str(pl.library_root())

    client.gui.add_html(HTML_MINI.format(url=url, root=root_txt))
    gui_cat = client.gui.add_text("分类", initial_value=pl.DEFAULT_CAT,
                                  hint="库里的目录，例如 Kimodo-SOMA / Mixamo")
    gui_name = client.gui.add_text("名称", initial_value="", hint="存成 Pose 用的名字，之后可在网页里改")
    gui_comment = client.gui.add_text("备注", initial_value="", hint="可选")
    gui_save = client.gui.add_button("保存当前帧为 Pose",
                                     hint="把播放头这一帧的全身姿势写进当前分类")
    gui_open = client.gui.add_button("打开动作库窗口", hint="浏览器里打开缩略图网格")
    gui_status = client.gui.add_text("状态", initial_value="就绪", disabled=True)

    @gui_save.on_click
    def _(_event=None):
        session = demo.client_sessions.get(client.client_id)
        msg = pl.save_from_session(session, gui_cat.value, gui_name.value, gui_comment.value)
        gui_status.value = msg

    @gui_open.on_click
    def _(_event=None):
        import webbrowser
        webbrowser.open(url)
        gui_status.value = "已在浏览器打开：%s" % url
