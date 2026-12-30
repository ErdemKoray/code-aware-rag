## The test set

| Repository | Precision | Recall | Path right | Method right | Left open | Dropped |
|---|---:|---:|---:|---:|---:|---:|
| easy-quick-form | 25/27 (93%) | 25/34 (74%) | 25/27 (93%) | 27/27 (100%) | 6 | 1 |
| hirenest | 57/114 (50%) | 57/58 (98%) | 58/58 (100%) | 57/58 (98%) | 0 | 0 |
| **All** | 82/141 (58%) | 82/92 (89%) | 83/85 (98%) | 84/85 (99%) | 6 | 1 |

Labels without a path, and what was given for them: call: nothing 2, wrapper: nothing 2, wrapper: without a path 4.

Errors: dropped 1, left open 6, not labelled 56, wrong method 1, wrong path 2

| Repository | Place | Error | Label | Extracted |
|---|---:|---:|---:|---:|
| easy-quick-form | `client/src/components/my-forms/NotificationsDialog.tsx:153` | left open | `PATCH /forms/{}/notifications` | `PATCH None` |
| easy-quick-form | `client/src/components/my-forms/NotificationsDialog.tsx:207` | left open | `PATCH /forms/{}/notifications` | `PATCH None` |
| easy-quick-form | `client/src/components/my-forms/NotificationsDialog.tsx:224` | wrong path | `POST /forms/{}/notifications/webhook-secret` | `POST /webhook-secret` |
| easy-quick-form | `client/src/components/my-forms/NotificationsDialog.tsx:237` | wrong path | `POST /forms/{}/notifications/webhook-test` | `POST /webhook-test` |
| easy-quick-form | `client/src/components/my-forms/SubmissionSettingsDialog.tsx:220` | left open | `PATCH /forms/{}/submission-settings` | `PATCH None` |
| easy-quick-form | `client/src/components/my-forms/SubmissionSettingsDialog.tsx:279` | left open | `PATCH /forms/{}/submission-settings` | `PATCH None` |
| easy-quick-form | `client/src/components/my-forms/SubmissionSettingsDialog.tsx:357` | left open | `PATCH /forms/{}/submission-settings` | `PATCH None` |
| easy-quick-form | `client/src/components/my-forms/SubmissionSettingsDialog.tsx:556` | left open | `PATCH /forms/{}/submission-settings` | `PATCH None` |
| easy-quick-form | `client/src/pages/CreateForm.tsx:82` | dropped | `PATCH /forms/{}` | `–` |
| hirenest | `frontend/src/app/api/backend/[...slug]/route.ts:117` | wrong method | `None /api/v1/{}` | `GET /api/v1/{}` |
| hirenest | `frontend/src/api/admin.api.ts:18` | not labelled | `–` | `GET /api/v1/admin/dashboard-stats` |
| hirenest | `frontend/src/api/admin.api.ts:27` | not labelled | `–` | `GET /api/v1/admin/candidates` |
| hirenest | `frontend/src/api/admin.api.ts:33` | not labelled | `–` | `PATCH /api/v1/admin/candidates/{}/moderate` |
| hirenest | `frontend/src/api/admin.api.ts:45` | not labelled | `–` | `GET /api/v1/admin/recruiters` |
| hirenest | `frontend/src/api/admin.api.ts:51` | not labelled | `–` | `PATCH /api/v1/admin/recruiters/{}/moderate` |
| hirenest | `frontend/src/api/admin.api.ts:65` | not labelled | `–` | `GET /api/v1/admin/jobs` |
| hirenest | `frontend/src/api/admin.api.ts:69` | not labelled | `–` | `PATCH /api/v1/admin/jobs/{}/moderate` |
| hirenest | `frontend/src/api/admin.api.ts:76` | not labelled | `–` | `GET /api/v1/admin/trash` |
| hirenest | `frontend/src/api/admin.api.ts:80` | not labelled | `–` | `POST /api/v1/admin/trash/restore` |
| hirenest | `frontend/src/api/admin.api.ts:84` | not labelled | `–` | `DELETE /api/v1/admin/trash/{}/{}` |
| hirenest | `frontend/src/api/admin.api.ts:88` | not labelled | `–` | `GET /api/v1/admin/profile` |
| hirenest | `frontend/src/api/admin.api.ts:92` | not labelled | `–` | `PATCH /api/v1/admin/profile` |
| hirenest | `frontend/src/api/admin.api.ts:98` | not labelled | `–` | `POST /api/v1/admin/profile/image` |
| hirenest | `frontend/src/api/admin.api.ts:108` | not labelled | `–` | `DELETE /api/v1/admin/profile/image` |
| hirenest | `frontend/src/api/admin.api.ts:112` | not labelled | `–` | `PATCH /api/v1/admin/change-password` |
| hirenest | `frontend/src/api/application.api.ts:6` | not labelled | `–` | `POST /api/v1/applications/apply` |
| hirenest | `frontend/src/api/application.api.ts:12` | not labelled | `–` | `GET /api/v1/applications/my-applications` |
| hirenest | `frontend/src/api/application.api.ts:19` | not labelled | `–` | `PATCH /api/v1/applications/{}/withdraw` |
| hirenest | `frontend/src/api/auth.api.ts:13` | not labelled | `–` | `POST /api/v1/auth/candidate/register` |
| hirenest | `frontend/src/api/auth.api.ts:17` | not labelled | `–` | `POST /api/v1/auth/recruiter/register` |
| hirenest | `frontend/src/api/auth.api.ts:21` | not labelled | `–` | `POST /api/v1/auth/verify-email` |
| hirenest | `frontend/src/api/auth.api.ts:27` | not labelled | `–` | `POST /api/v1/auth/verify-email/credentials` |
| hirenest | `frontend/src/api/auth.api.ts:34` | not labelled | `–` | `POST /api/v1/auth/resend-verification` |
| hirenest | `frontend/src/api/auth.api.ts:40` | not labelled | `–` | `POST /api/v1/auth/forgot-password` |
| hirenest | `frontend/src/api/auth.api.ts:44` | not labelled | `–` | `POST /api/v1/auth/reset-password` |
| hirenest | `frontend/src/api/auth.api.ts:48` | not labelled | `–` | `POST /api/v1/auth/login` |
| hirenest | `frontend/src/api/auth.api.ts:52` | not labelled | `–` | `POST /api/v1/auth/refresh-token` |
| hirenest | `frontend/src/api/auth.api.ts:56` | not labelled | `–` | `POST /api/v1/auth/logout` |
| hirenest | `frontend/src/api/auth.api.ts:60` | not labelled | `–` | `GET /api/v1/auth/me` |
| hirenest | `frontend/src/api/bookmark.api.ts:6` | not labelled | `–` | `POST /api/v1/bookmarks/toggle` |
| hirenest | `frontend/src/api/bookmark.api.ts:13` | not labelled | `–` | `GET /api/v1/bookmarks` |
| hirenest | `frontend/src/api/bookmark.api.ts:17` | not labelled | `–` | `DELETE /api/v1/bookmarks/{}` |
| hirenest | `frontend/src/api/candidate.api.ts:10` | not labelled | `–` | `GET /api/v1/candidate/profile` |
| hirenest | `frontend/src/api/candidate.api.ts:14` | not labelled | `–` | `PATCH /api/v1/candidate/profile` |
| hirenest | `frontend/src/api/candidate.api.ts:18` | not labelled | `–` | `GET /api/v1/candidate/dashboard-stats` |
| hirenest | `frontend/src/api/candidate.api.ts:22` | not labelled | `–` | `GET /api/v1/recommendations` |
| hirenest | `frontend/src/api/category.api.ts:10` | not labelled | `–` | `GET /api/v1/categories` |
| hirenest | `frontend/src/api/category.api.ts:14` | not labelled | `–` | `GET /api/v1/categories/{}` |
| hirenest | `frontend/src/api/category.api.ts:20` | not labelled | `–` | `POST /api/v1/categories` |
| hirenest | `frontend/src/api/category.api.ts:27` | not labelled | `–` | `PATCH /api/v1/categories/{}` |
| hirenest | `frontend/src/api/category.api.ts:31` | not labelled | `–` | `DELETE /api/v1/categories/{}` |
| hirenest | `frontend/src/api/job.api.ts:11` | not labelled | `–` | `GET /api/v1/jobs` |
| hirenest | `frontend/src/api/job.api.ts:15` | not labelled | `–` | `GET /api/v1/jobs/{}` |
| hirenest | `frontend/src/api/job.api.ts:21` | not labelled | `–` | `POST /api/v1/jobs/generate-description` |
| hirenest | `frontend/src/api/recruiter.api.ts:17` | not labelled | `–` | `GET /api/v1/recruiter/profile` |
| hirenest | `frontend/src/api/recruiter.api.ts:21` | not labelled | `–` | `PATCH /api/v1/recruiter/profile` |
| hirenest | `frontend/src/api/recruiter.api.ts:25` | not labelled | `–` | `GET /api/v1/recruiter/dashboard-stats` |
| hirenest | `frontend/src/api/recruiter.api.ts:31` | not labelled | `–` | `GET /api/v1/recruiter/applicants` |
| hirenest | `frontend/src/api/recruiter.api.ts:37` | not labelled | `–` | `PATCH /api/v1/recruiter/applicants/{}/status` |
| hirenest | `frontend/src/api/recruiter.api.ts:44` | not labelled | `–` | `GET /api/v1/jobs/my-jobs` |
| hirenest | `frontend/src/api/recruiter.api.ts:48` | not labelled | `–` | `POST /api/v1/jobs` |
| hirenest | `frontend/src/api/recruiter.api.ts:52` | not labelled | `–` | `PATCH /api/v1/jobs/{}` |
| hirenest | `frontend/src/api/recruiter.api.ts:56` | not labelled | `–` | `DELETE /api/v1/jobs/{}` |
| hirenest | `frontend/src/api/recruiter.api.ts:62` | not labelled | `–` | `POST /api/v1/jobs/generate-description` |
| hirenest | `frontend/src/api/recruiter.api.ts:69` | not labelled | `–` | `GET /api/v1/recruiter/jobs/{}/matched-candidates` |
| hirenest | `frontend/src/app/api/backend/[...slug]/route.ts:117` | not labelled | `–` | `GET /api/v1` |
