# PPT Builder Studio on Render

This directory packages the public Teams-style chat and the Evidence Library for the leadership demo. The canonical [deployment and recovery guide](../../docs/DEPLOYMENT.md) covers the Blueprint, Node/Python prerequisites, pinned NSA template, required private original-page package, request ledger, budget constraints and expiry checks.

| To inspect | Go to |
|---|---|
| Public Teams-style conversation | [Render demo](https://amr-studio-demo.onrender.com/) |
| Public checked-source search and editable export | [Evidence Library](https://amr-studio-demo.onrender.com/library/) |
| Developer configuration | [Local Studio developer guide](../../docs/studio/DEVELOPER.md). The leadership package redirects `/studio` to chat. |
| Offline support, including the Studio asset routing defect | [Known issues](../../docs/KNOWN_ISSUES.md) and [test guide](../../docs/TESTING_GUIDE.md) |

For a configured **local rehearsal**, run `npm ci` and `npm start` from this directory after arranging the documented build inputs. The default preview is `http://127.0.0.1:10000/`. The no-key Node tests can run before installation. [Testing guide](../../docs/TESTING_GUIDE.md#repeat-the-inexpensive-checks)
