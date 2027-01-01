# Calls, endpoints, SQL and links: the test set

Made by `python -m coderag.eval.links`; what is labelled and how it is compared is in [eval/README.md](../../../eval/README.md). Repositories that the session which wrote the extractors had not seen. Measured once.

Extractors and linker as of `12ee98e`.

## Calls to an API

Goal: precision 95%, recall 80%. Reached: 95.6% and 89.4%.

| Repository | Precision | Recall | Method same | Path same | Host same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| shop-pulse | 98/107 (92%) | 98/106 (92%) | 100/101 (99%) | 98/101 (97%) | 88/101 (87%) | 1 | 1 | 4 |
| financetracker | 45/45 (100%) | 45/63 (71%) | 45/45 (100%) | 45/45 (100%) | 45/45 (100%) | 0 | 0 | 18 |
| netshield | 94/96 (98%) | 94/96 (98%) | 96/96 (100%) | 94/96 (98%) | 96/96 (100%) | 0 | 0 | 0 |
| **All** | 237/248 (96%) | 237/265 (89%) | 241/242 (100%) | 237/242 (98%) | 229/242 (95%) | 1 | 1 | 22 |

Labels without an answer, and what was given for them: wrapper: nothing 1, wrapper: with an answer 4, wrapper: without an answer 19.

Reasons of open records: `parameter` 26.

Errors: among the candidates 1, answer where there is none 4, dropped 22, left open 1, not labelled 2, wrong 4.

| Repository | Place | Error | Label | Record | Reason |
|---|---:|---:|---:|---:|---:|
| shop-pulse | `collector/chats/adapters/douyin/collect.mjs:207` | left open | `POST · /backstage/fuzzySearchConversation · https://pigeon.jinritemai.com` | `POST · – · –` | parameter |
| shop-pulse | `collector/chats/adapters/qianniu/collect.mjs:134` | answer where there is none | `GET · – · –` | `GET · /h5/{}/1.0 · https://h5api.m.taobao.com` |  |
| shop-pulse | `collector/chats/adapters/qianniu/collect.mjs:252` | dropped | `GET · /h5/mtop.taobao.wireless.amp2.paas.conversation.list/1.0 · https://h5api.m.taobao.com` | – |  |
| shop-pulse | `collector/chats/adapters/qianniu/collect.mjs:262` | dropped | `GET · /h5/mtop.taobao.wireless.amp2.paas.conversation.list/1.0 · https://h5api.m.taobao.com` | – |  |
| shop-pulse | `collector/chats/adapters/qianniu/collect.mjs:293` | dropped | `GET · /h5/mtop.taobao.wireless.amp2.im.paas.message.list/1.0 · https://h5api.m.taobao.com` | – |  |
| shop-pulse | `collector/industry/scripts/taotian.cjs:28` | answer where there is none | `POST · – · –` | `POST · /browser/{} · http://127.0.0.1:54345` |  |
| shop-pulse | `collector/shops/adapters/pdd/browser.mjs:19` | answer where there is none | `POST · – · –` | `POST · /browser/{} · http://127.0.0.1:54345` |  |
| shop-pulse | `frontend/src/IndustryIntel.tsx:70` | among the candidates | `POST · /api/industry/intelligence/sync · –` | `GET · /api/industry/intelligence · –` |  |
| shop-pulse | `frontend/src/IndustryLibrary.tsx:235` | answer where there is none | `GET · – · –` | `GET · /api/industry/library · –` |  |
| shop-pulse | `frontend/src/IndustryLibrary.tsx:652` | dropped | `GET · /api/industry/library · –` | – |  |
| shop-pulse | `frontend/src/main.tsx:211` | wrong | `GET · /api/{}/{}/dashboard · –` | `GET · /api/real/{}/dashboard · –` |  |
| shop-pulse | `frontend/src/main.tsx:226` | wrong | `POST · /api/{}/{}/issues/{}/transitions · –` | `POST · /api/real/{}/issues/{}/transitions · –` |  |
| shop-pulse | `frontend/src/ApiDocs.tsx:314` | not labelled | – | `GET · /api/health · –` |  |
| shop-pulse | `frontend/src/ApiDocs.tsx:319` | not labelled | – | `GET · /api/health · –` |  |
| financetracker | `web/src/pages/Settings.tsx:117` | dropped | `POST · /api/connections/simplefin · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:118` | dropped | `DELETE · /api/connections/simplefin · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:122` | dropped | `POST · /api/sync/simplefin · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:155` | dropped | `POST · /api/connections/coinbase · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:156` | dropped | `DELETE · /api/connections/coinbase · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:160` | dropped | `POST · /api/sync/crypto · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:195` | dropped | `POST · /api/wallets · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:196` | dropped | `DELETE · /api/wallets/{} · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:201` | dropped | `POST · /api/sync/crypto · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:252` | dropped | `POST · /api/connections/etherscan · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:253` | dropped | `DELETE · /api/connections/etherscan · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:333` | dropped | `POST · /api/import/preview · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:348` | dropped | `POST · /api/import · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:423` | dropped | `POST · /api/category-rules · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:424` | dropped | `DELETE · /api/category-rules/{} · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:425` | dropped | `POST · /api/category-rules/apply · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:517` | dropped | `PUT · /api/vault/settings · –` | – |  |
| financetracker | `web/src/pages/Settings.tsx:518` | dropped | `POST · /api/vault/change-password · –` | – |  |
| netshield | `frontend/src/components/AnomalyInsights.jsx:192` | wrong | `POST · /api/v1/network/suspicious-reports/{}/{} · https://netshield-ai-ra3e.onrender.com` | `POST · /api/v1/network/suspicious-reports/{}/take-action · https://netshield-ai-ra3e.onrender.com` |  |
| netshield | `frontend/src/pages/AnalyticsDashboard.jsx:316` | wrong | `GET · /api/v1/analytics/threat-report/{} · https://netshield-ai-ra3e.onrender.com` | `GET · /api/v1/analytics/threat-report/pdf · https://netshield-ai-ra3e.onrender.com` |  |

## Endpoints of FastAPI with their whole path

Goal: precision 95%, recall 90%. Reached: 100.0% and 100.0%.

| Repository | Precision | Recall | Method same | Path same | Handler same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| shop-pulse | 81/81 (100%) | 81/81 (100%) | 81/81 (100%) | 81/81 (100%) | 81/81 (100%) | 0 | 0 | 0 |
| netshield | 88/88 (100%) | 88/88 (100%) | 88/88 (100%) | 88/88 (100%) | 88/88 (100%) | 0 | 0 | 0 |
| **All** | 169/169 (100%) | 169/169 (100%) | 169/169 (100%) | 169/169 (100%) | 169/169 (100%) | 0 | 0 | 0 |

Labels without an answer, and what was given for them: unserved: without an answer 1.

Reasons of open records: `prefix` 1.

## SQL

Goal: precision 90%, recall 80%. Reached: 100.0% and 95.7%.

| Repository | Precision | Recall | Operation same | Table same | Among candidates | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|---:|
| shop-pulse | 278/278 (100%) | 278/298 (93%) | 278/278 (100%) | 278/278 (100%) | 0 | 0 | 20 |
| netshield | 168/168 (100%) | 168/168 (100%) | 168/168 (100%) | 168/168 (100%) | 0 | 0 | 0 |
| **All** | 446/446 (100%) | 446/466 (96%) | 446/446 (100%) | 446/446 (100%) | 0 | 0 | 20 |

Weighted by the size of the strata: precision 100.0%, recall 96.1%.

Errors: dropped 20.

| Repository | Place | Error | Label | Record | Reason |
|---|---:|---:|---:|---:|---:|
| shop-pulse | `backend/app/library.py:288` | dropped | `read · image_queue · –` | – |  |
| shop-pulse | `backend/app/library.py:288` | dropped | `read · products · –` | – |  |
| shop-pulse | `backend/app/library.py:343` | dropped | `read · keywords · –` | – |  |
| shop-pulse | `backend/app/live.py:21` | dropped | `read · observations · –` | – |  |
| shop-pulse | `backend/app/live.py:22` | dropped | `read · keywords · –` | – |  |
| shop-pulse | `backend/app/live.py:22` | dropped | `read · snapshots · –` | – |  |
| shop-pulse | `backend/app/live.py:32` | dropped | `read · observations · –` | – |  |
| shop-pulse | `backend/app/live.py:32` | dropped | `read · products · –` | – |  |
| shop-pulse | `backend/app/live.py:32` | dropped | `read · snapshots · –` | – |  |
| shop-pulse | `backend/app/live.py:33` | dropped | `read · keywords · –` | – |  |
| shop-pulse | `backend/app/live.py:65` | dropped | `read · keywords · –` | – |  |
| shop-pulse | `backend/app/live.py:65` | dropped | `read · observations · –` | – |  |
| shop-pulse | `backend/app/live.py:65` | dropped | `read · products · –` | – |  |
| shop-pulse | `backend/app/live.py:65` | dropped | `read · snapshots · –` | – |  |
| shop-pulse | `backend/app/live.py:75` | dropped | `read · keywords · –` | – |  |
| shop-pulse | `backend/app/live.py:75` | dropped | `read · observations · –` | – |  |
| shop-pulse | `backend/app/live.py:75` | dropped | `read · products · –` | – |  |
| shop-pulse | `backend/app/live.py:75` | dropped | `read · snapshots · –` | – |  |
| shop-pulse | `backend/app/live.py:112` | dropped | `read · image_queue · –` | – |  |
| shop-pulse | `backend/app/live.py:112` | dropped | `read · products · –` | – |  |

## Links from a call to its endpoint

Goal: at most 2% wrong, at least 90% found. Reached: 1.5% wrong, 77.6% found.

| Repository | Wrong | Found | Found where the call is right | Ambiguous calls | with the right one among them |
|---|---:|---:|---:|---:|---:|
| shop-pulse | 3/51 (6%) | 48/80 (60%) | 44/75 (59%) | 1 | 1 |
| financetracker | 0/46 (0%) | 46/64 (72%) | 46/46 (100%) | 0 | 0 |
| netshield | 0/97 (0%) | 97/102 (95%) | 93/98 (95%) | 1 | 1 |
| **All** | 3/194 (2%) | 191/246 (78%) | 183/219 (84%) | 2 | 2 |

| The label says | The linker says | Calls |
|---|---|---:|
| endpoint | ambiguous | 2 |
| endpoint | matched | 183 |
| endpoint | nothing | 19 |
| endpoint | unmatched: method | 3 |
| endpoint | unmatched: missing | 23 |
| external | nothing | 3 |
| external | unmatched: missing | 31 |
| external | unmatched: open | 1 |
| unknown | matched | 1 |
| unknown | nothing | 1 |
| unknown | unmatched: external | 1 |
| unknown | unmatched: missing | 2 |
| unknown | unmatched: open | 19 |

| Repository | Call | Error | Label | Linker |
|---|---|---|---|---|
| shop-pulse | `collector/ui/src/CollectorApp.tsx:388` | not found | collector/web_ui.py:306 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:457` | not found | collector/web_ui.py:285 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:471` | not found | collector/web_ui.py:288 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:485` | not found | collector/web_ui.py:303 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:510` | not found | collector/web_ui.py:396 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:541` | not found | collector/web_ui.py:679 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:619` | not found | collector/web_ui.py:515 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:637` | not found | collector/web_ui.py:913 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:650` | not found | collector/web_ui.py:465 | unmatched: method |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:674` | not found | collector/web_ui.py:564 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:694` | not found | collector/web_ui.py:436 | unmatched: method |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:718` | not found | collector/web_ui.py:334 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:749` | not found | collector/web_ui.py:700 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:782` | not found | collector/web_ui.py:763, collector/web_ui.py:723, collector/web_ui.py:743 | unmatched: method |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:798` | not found | collector/web_ui.py:782 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:816` | not found | collector/web_ui.py:803, collector/web_ui.py:822 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:838` | not found | collector/web_ui.py:621 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:854` | not found | collector/web_ui.py:633 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:867` | not found | collector/web_ui.py:841 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:904` | not found | collector/web_ui.py:664 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:932` | not found | collector/web_ui.py:655 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:942` | not found | collector/web_ui.py:647 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:953` | not found | collector/web_ui.py:639 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:965` | not found | collector/web_ui.py:885 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:975` | not found | collector/web_ui.py:864 | unmatched: missing |
| shop-pulse | `collector/ui/src/CollectorApp.tsx:987` | not found | collector/web_ui.py:334 | unmatched: missing |
| shop-pulse | `frontend/src/IndustryLibrary.tsx:235` | wrong link | unknown | matched (backend/app/library.py:259) |
| shop-pulse | `frontend/src/IndustryLibrary.tsx:652` | not found | backend/app/library.py:259 | nothing |
| shop-pulse | `frontend/src/IndustryLibrary.tsx:665` | not found | backend/app/library.py:328, backend/app/library.py:362 | ambiguous (backend/app/library.py:328, backend/app/library.py:362, backend/app/library.py:449, backend/app/library.py:542) |
| shop-pulse | `frontend/src/ApiDocs.tsx:314` | link of a call that is not labelled | – | matched (backend/app/main.py:120) |
| shop-pulse | `frontend/src/ApiDocs.tsx:319` | link of a call that is not labelled | – | matched (backend/app/main.py:120) |
| financetracker | `web/src/pages/Settings.tsx:117` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:58 | nothing |
| financetracker | `web/src/pages/Settings.tsx:118` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:107 | nothing |
| financetracker | `web/src/pages/Settings.tsx:122` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:181 | nothing |
| financetracker | `web/src/pages/Settings.tsx:155` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:79 | nothing |
| financetracker | `web/src/pages/Settings.tsx:156` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:107 | nothing |
| financetracker | `web/src/pages/Settings.tsx:160` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:174 | nothing |
| financetracker | `web/src/pages/Settings.tsx:195` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:131 | nothing |
| financetracker | `web/src/pages/Settings.tsx:196` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:155 | nothing |
| financetracker | `web/src/pages/Settings.tsx:201` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:174 | nothing |
| financetracker | `web/src/pages/Settings.tsx:252` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:101 | nothing |
| financetracker | `web/src/pages/Settings.tsx:253` | not found | src/FinanceTracker.Api/Endpoints/ConnectionEndpoints.cs:107 | nothing |
| financetracker | `web/src/pages/Settings.tsx:333` | not found | src/FinanceTracker.Api/Endpoints/ImportEndpoints.cs:24 | nothing |
| financetracker | `web/src/pages/Settings.tsx:348` | not found | src/FinanceTracker.Api/Endpoints/ImportEndpoints.cs:41 | nothing |
| financetracker | `web/src/pages/Settings.tsx:423` | not found | src/FinanceTracker.Api/Endpoints/TransactionEndpoints.cs:72 | nothing |
| financetracker | `web/src/pages/Settings.tsx:424` | not found | src/FinanceTracker.Api/Endpoints/TransactionEndpoints.cs:80 | nothing |
| financetracker | `web/src/pages/Settings.tsx:425` | not found | src/FinanceTracker.Api/Endpoints/TransactionEndpoints.cs:83 | nothing |
| financetracker | `web/src/pages/Settings.tsx:517` | not found | src/FinanceTracker.Api/Endpoints/VaultEndpoints.cs:111 | nothing |
| financetracker | `web/src/pages/Settings.tsx:518` | not found | src/FinanceTracker.Api/Endpoints/VaultEndpoints.cs:99 | nothing |
| netshield | `frontend/src/pages/Alerts.jsx:184` | not found | backend/app/routers/network.py:520, backend/app/routers/network.py:532 | ambiguous (backend/app/routers/network.py:520, backend/app/routers/network.py:532) |
| netshield | `frontend/src/pages/IntrusionPrediction.jsx:461` | not found | backend/app/routers/intrusion.py:44, backend/app/routers/intrusion.py:53, backend/app/routers/intrusion.py:62, backend/app/routers/intrusion.py:71 | matched (backend/app/routers/intrusion.py:44) |

## What the coverage report says

Without the calls of tests. A wrapper is a call whose path is a parameter of the function around it: what calls the function is counted.

| Repository | Calls | Matched | Ambiguous | `external` | `method` | `missing` | Wrappers |
|---|---:|---:|---:|---:|---:|---:|---:|
| shop-pulse | 107 | 46/107 (43%) | 1 | 1 | 3 | 56 | 18 |
| financetracker | 45 | 45/45 (100%) | 0 | 0 | 0 | 0 | 7 |
| netshield | 96 | 95/96 (99%) | 1 | 0 | 0 | 0 | 1 |
