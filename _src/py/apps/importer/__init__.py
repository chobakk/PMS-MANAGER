"""PMS MANAGER Importer inside the universal window: the existing Tkinter app (vendored in core/, see tools/vendor_importer.py) built into a frame.
It keeps its own database layer (Windows login / conn.json through ppcsql.exe or sqlcmd): it needs write rights the other apps never get."""
import os, sys


def create(parent, ctx):
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.join(ctx.data_dir, 'importer')
    os.makedirs(data, exist_ok=True)
    os.environ.setdefault('PPC_DATA', data)             # settings, logs, temp of the importer (read at import time)
    os.environ['PPC_NO_SOURCE_SYNC'] = '1'              # the exe updates itself as a whole, not file by file
    for p in (os.path.join(here, 'core'), here):
        if p not in sys.path:
            sys.path.insert(0, p)
    try:                                               # who is signed in (access log, feedback menu): before the window is built
        import site_access
        site_access.USER.update(name=ctx.user, display=ctx.display, role=ctx.role, must=False)
    except Exception as e:
        print('importer: site_access:', e)
    import app_tools as T
    st = T.load_settings()
    if False:                         # first time in the universal window: the dark look (View menu can change it)
        st.update(theme='dark', light_default_20261124=True, univ_look=True)
        T.save_settings(st)
    import embed
    embed.EmbedRoot.parent = parent
    import importer_core
    app = importer_core.App()
    try:
        app.on_close = ctx.back                        # its "Sign out (closes the app)" menu entry goes back to the app list
        site_access.attach(app)
    except Exception as e:
        print('importer: site_access.attach failed:', e)
    try:
        app._close_splash()
    except Exception:
        pass
    return app
