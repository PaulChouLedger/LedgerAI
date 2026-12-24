// The browser of a network's sign-in page (PortalPage.qml loads it). It shows pages of the web and nothing
// else: no other window, no file, no download, no permission, no menu; and nothing it is given is kept (the
// profile is off the record). `type` puts what the face's keys typed in the field the page has selected.
import QtQuick
import QtWebEngine

WebEngineView {
    id: view
    property bool failed: false              // its process ended: the page cannot be shown
    signal pageLoaded()
    profile: WebEngineProfile {
        offTheRecord: true
        httpCacheType: WebEngineProfile.MemoryHttpCache
        persistentCookiesPolicy: WebEngineProfile.NoPersistentCookies
        onDownloadRequested: (download) => download.cancel()
    }
    settings.pluginsEnabled: false
    settings.javascriptCanOpenWindows: false
    settings.localContentCanAccessFileUrls: false
    settings.localContentCanAccessRemoteUrls: false
    // A page that would open another window opens in this one.
    onNewWindowRequested: (request) => { view.url = request.requestedUrl }
    onNavigationRequested: (request) => { if (!/^https?:/i.test(request.url.toString())) request.reject() }
    onFileDialogRequested: (request) => { request.accepted = true; request.dialogReject() }
    onContextMenuRequested: (request) => { request.accepted = true }
    onPermissionRequested: (permission) => permission.deny()
    onLoadingChanged: (loading) => { if (loading.status === WebEngineLoadingInfo.LoadSucceededStatus) view.pageLoaded() }
    onRenderProcessTerminated: view.failed = true

    function type(text) {
        view.runJavaScript("(function (t) {"
            + " var e = document.activeElement;"
            + " if (!e || !('value' in e) || e.disabled || e.readOnly) return;"
            + " var d = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value');"
            + " if (d && d.set) d.set.call(e, t); else e.value = t;"
            + " e.dispatchEvent(new Event('input', {bubbles: true}));"
            + " e.dispatchEvent(new Event('change', {bubbles: true}));"
            + "})(" + JSON.stringify(text) + ")")
    }
}
