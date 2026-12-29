# Scrolling inside a field

When the pointer is over a scrollable description, the field handles
vertical input even at the top and bottom. Move the pointer outside the
field to scroll the page. If the text fits, the nearest scrollable ancestor
receives the movement.

[VerticalScrollChain.qml](../yt_downloader/qt_quick/VerticalScrollChain.qml)
checks the current geometry on every event. It clamps movement at the edge
and consumes the delta once. A pause, reversal or new gesture does not
transfer control to the page. Horizontal rails can handle horizontal input
separately.

## Check the behavior

With the development environment active, run the
[scrolling tests](../tests/test_qt_vertical_scroll_chain.py).

```sh
python -m pytest -q tests/test_qt_vertical_scroll_chain.py
```

On a desktop, repeat the following checks with a wheel and a trackpad.

1. Open a long description in Library. Scroll to each edge, keep scrolling,
   pause and reverse direction. Only the description should move.
2. Move the pointer over the surrounding page. Verify that the page scrolls.
3. Switch to a short description or resize the window until the text fits.
   Scrolling over the field should move the page without a jump.
4. Make the text overflow again. Check keyboard scrolling, focus, selection
   and copy as well as fine trackpad movements.

Record the platform, input device and tested build for a native check.
Synthetic events exercise routing and geometry. Physical momentum and
platform preferences need a device check.
