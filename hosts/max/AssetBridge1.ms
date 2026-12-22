-- Installed in <userScripts>/startup. Register an action for Customize UI.
macroScript AssetBridgeOpen
    category:"Asset Bridge"
    internalCategory:"Asset Bridge"
    buttonText:"Asset Bridge"
    toolTip:"Asset Bridge"
(
    on execute do
        python.Execute "from asset_bridge_suite import max_panel as _ab_max; _ab_max.show()"
)

(
    local bootstrap = "import os, sys, pymxs\n" +
        "_ab_path = os.path.join(str(pymxs.runtime.getDir(pymxs.runtime.Name('userScripts'))), 'AssetBridge1')\n" +
        "if _ab_path not in sys.path: sys.path.insert(0, _ab_path)\n" +
        "from asset_bridge_suite import max_panel as _ab_max\n" +
        "_ab_max.install_toolbar()"
    python.Execute bootstrap
)
