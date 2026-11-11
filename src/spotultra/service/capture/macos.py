import time
from pathlib import Path

from ...errors import ServiceError
from . import document
from .session import Session

try:
    import AppKit
    import Foundation
    import WebKit
    from PyObjCTools import AppHelper
except ImportError as e:
    raise ServiceError(f"page capture on macOS needs the pyobjc-framework-WebKit package: {e}") from None

VISIBLE = "_setWindowOcclusionDetectionEnabled:"
FAR = -20000


class _Delegate(AppKit.NSObject):
    def userContentController_didReceiveScriptMessage_(self, controller, message):
        self.session.message(str(message.body()))

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, view, action, decide):
        url, frame = action.request().URL(), action.targetFrame()
        allowed = self.session.navigation(str(url.scheme() or ""), str(url.host() or ""), None if frame is None else bool(frame.isMainFrame()))
        decide(WebKit.WKNavigationActionPolicyAllow if allowed else WebKit.WKNavigationActionPolicyCancel)


class _Engine:
    def __init__(self, view, size: tuple[int, int], out: Path):
        self.view, self.size, self.out = view, size, out

    def run(self, script: str) -> None:
        self.view.evaluateJavaScript_completionHandler_(script, lambda value, error: None)

    def later(self, seconds: float, action) -> None:
        AppHelper.callLater(seconds, action)

    def stop(self) -> None:
        AppHelper.stopEventLoop()

    def snapshot(self, done) -> None:
        choice = WebKit.WKSnapshotConfiguration.alloc().init()
        choice.setRect_(Foundation.NSMakeRect(0, 0, *self.size))
        choice.setAfterScreenUpdates_(True)
        self.view.takeSnapshotWithConfiguration_completionHandler_(choice, lambda image, error: done(*self._written(image, error)))

    def _written(self, image, error) -> tuple[list[int] | None, str | None]:
        if image is None:
            return None, f"the rendered page could not be captured: {error}"
        bitmap = AppKit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
        data = bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
        if not data.writeToFile_atomically_(str(self.out), True):
            return None, f"the capture could not be written to {self.out}"
        return [int(bitmap.pixelsWide()), int(bitmap.pixelsHigh())], None


def _view(delegate, size: tuple[int, int]):
    choice = WebKit.WKWebViewConfiguration.alloc().init()
    choice.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.nonPersistentDataStore())
    choice.userContentController().addScriptMessageHandler_name_(delegate, document.CHANNEL)
    view = WebKit.WKWebView.alloc().initWithFrame_configuration_(Foundation.NSMakeRect(0, 0, *size), choice)
    if not view.respondsToSelector_(VISIBLE):
        raise ServiceError("this macOS WebKit cannot render a page that is not on screen, so the deployed page cannot be captured here")
    view.setNavigationDelegate_(delegate)
    return view


def _hidden_window(view, size: tuple[int, int]):
    rect = Foundation.NSMakeRect(0, 0, *size)
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        rect, AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False
    )
    window.setReleasedWhenClosed_(False)
    window.setContentView_(view)
    view._setWindowOcclusionDetectionEnabled_(False)
    window.setIgnoresMouseEvents_(True)
    window.setFrameOrigin_(Foundation.NSMakePoint(FAR, FAR))
    window.orderFrontRegardless()
    return window


def _release(view, window) -> None:
    view.configuration().userContentController().removeScriptMessageHandlerForName_(document.CHANNEL)
    view.setNavigationDelegate_(None)
    window.orderOut_(None)
    window.close()


def page(token: str, embed_url: str, report: str, page_name: str, size: tuple[int, int], out: Path, settle: float, timeout: float) -> dict:
    started = time.monotonic()
    AppKit.NSApplication.sharedApplication().setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
    delegate = _Delegate.alloc().init()
    view = _view(delegate, size)
    session = Session(token, embed_url, report, page_name, settle, _Engine(view, size, out))
    delegate.session = session
    window = _hidden_window(view, size)
    try:
        view.loadHTMLString_baseURL_(document.html(size), None)
        AppHelper.callLater(timeout, session.expire)
        AppHelper.runConsoleEventLoop(installInterrupt=True)
    finally:
        _release(view, window)
    return session.outcome(out, time.monotonic() - started)
