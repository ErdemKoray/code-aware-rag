# From the front end to the files behind the API

Made by `python -m coderag.eval.reach_front` from the symbol graphs; no search, no model. What is counted is defined in [eval/README.md](../../../eval/README.md). The walk starts at the definition that holds the first `ui` place a question of the cross-stack golden set needs, goes from a call to the endpoint that answers it (`matched` only), and on along the links behind the API. 45 questions, 48 files of `service` and 57 files of `data` (a file is counted once for each question and layer that needs it).

**Steps are counted from the endpoint.** Step 0 is the file of the endpoint itself.

## Files reached

| Repository | Layer | Step 0 | ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 | Any step |
|---|---:|---:|---:|---:|---:|---:|---:|
| tempo | service | 0/19 (0%) | 8/19 (42%) | 9/19 (47%) | 9/19 (47%) | 9/19 (47%) | **9/19 (47%)** |
| tempo | data | 7/18 (39%) | 12/18 (67%) | 13/18 (72%) | 13/18 (72%) | 14/18 (78%) | **14/18 (78%)** |
| openstudy | service | 2/12 (17%) | 6/12 (50%) | 9/12 (75%) | 9/12 (75%) | 9/12 (75%) | **9/12 (75%)** |
| openstudy | data | 0/21 (0%) | 6/21 (29%) | 15/21 (71%) | 15/21 (71%) | 15/21 (71%) | **15/21 (71%)** |
| bucketwise | service | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | **0/17 (0%)** |
| bucketwise | data | 0/18 (0%) | 0/18 (0%) | 0/18 (0%) | 0/18 (0%) | 0/18 (0%) | **0/18 (0%)** |

## Places reached: a definition that holds the required lines

| Repository | Layer | Step 0 | ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 | Any step |
|---|---:|---:|---:|---:|---:|---:|---:|
| tempo | service | 0/19 (0%) | 6/19 (32%) | 6/19 (32%) | 7/19 (37%) | 8/19 (42%) | **9/19 (47%)** |
| tempo | data | 5/18 (28%) | 9/18 (50%) | 9/18 (50%) | 10/18 (56%) | 11/18 (61%) | **11/18 (61%)** |
| openstudy | service | 0/12 (0%) | 6/12 (50%) | 9/12 (75%) | 9/12 (75%) | 9/12 (75%) | **9/12 (75%)** |
| openstudy | data | 0/21 (0%) | 6/21 (29%) | 15/21 (71%) | 15/21 (71%) | 15/21 (71%) | **15/21 (71%)** |
| bucketwise | service | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | 0/17 (0%) | **0/17 (0%)** |
| bucketwise | data | 0/18 (0%) | 0/18 (0%) | 0/18 (0%) | 0/18 (0%) | 0/18 (0%) | **0/18 (0%)** |

## From the front end to the endpoint

Median (range) over the questions; the link from the call to the endpoint is counted.

| Repository | Reach an endpoint | Reach the one of their `entry` | Links to that one | Endpoints reached | Files of the front end on the way |
|---|---:|---:|---:|---:|---:|
| tempo | 11/15 (73%) | 9/15 (60%) | 2 (2–3) | 1 (0–33) | 7 (3–29) |
| openstudy | 15/15 (100%) | 14/15 (93%) | 2 (2–2) | 3 (1–13) | 8 (5–19) |
| bucketwise | 0/15 (0%) | 0/15 (0%) | – | 0 (0–0) | 11 (3–31) |

## All the files reached behind the endpoints, needed or not

| Repository | Step 0 | Step 1 | Step 2 | Step 3 | Step 4 | Step 5 | Step 6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| tempo | 1 (0–6) | 5 (0–36) | 16 (0–49) | 19 (0–56) | 20 (0–57) | 21 (0–61) | 21 (0–62) |
| openstudy | 1 (1–3) | 4 (2–7) | 6 (3–10) | 7 (4–14) | 7 (4–14) | 7 (4–14) | 7 (4–14) |
| bucketwise | 0 (0–0) | 0 (0–0) | 0 (0–0) | 0 (0–0) | 0 (0–0) | 0 (0–0) | 0 (0–0) |

## Other ways through the same graph

Not part of the definition; they show what the start, the links of data and the choice of an endpoint are worth. Files and lines are those reached in any number of steps. A repository without endpoints starts the last walk at the `api` places of the question, as if an adapter had found them.

| Walk | Repository | Service, files | Data, files | Service, lines | Data, lines | Files reached, median, at 1 / 2 / 3 steps |
|---|---:|---:|---:|---:|---:|---:|
| from the first `ui` place, through any endpoint (the definition) | tempo | 9/19 | 14/18 | 9/19 | 11/18 | 5 / 16 / 19 |
| from the first `ui` place, through any endpoint (the definition) | openstudy | 9/12 | 15/21 | 9/12 | 15/21 | 4 / 6 / 7 |
| from the first `ui` place, through any endpoint (the definition) | bucketwise | 0/17 | 0/18 | 0/17 | 0/18 | 0 / 0 / 0 |
| the same without the links of data | tempo | 9/19 | 13/18 | 9/19 | 11/18 | 4 / 5 / 5 |
| the same without the links of data | openstudy | 9/12 | 15/21 | 9/12 | 15/21 | 4 / 6 / 7 |
| the same without the links of data | bucketwise | 0/17 | 0/18 | 0/17 | 0/18 | 0 / 0 / 0 |
| the same, only through the endpoint of the question | tempo | 9/19 | 12/18 | 8/19 | 11/18 | 4 / 7 / 18 |
| the same, only through the endpoint of the question | openstudy | 9/12 | 15/21 | 9/12 | 15/21 | 3 / 4 / 6 |
| the same, only through the endpoint of the question | bucketwise | 0/17 | 0/18 | 0/17 | 0/18 | 0 / 0 / 0 |
| from every `ui` place of the question, through any endpoint | tempo | 19/19 | 18/18 | 19/19 | 17/18 | 8 / 21 / 21 |
| from every `ui` place of the question, through any endpoint | openstudy | 12/12 | 17/21 | 12/12 | 17/21 | 4 / 6 / 7 |
| from every `ui` place of the question, through any endpoint | bucketwise | 0/17 | 0/18 | 0/17 | 0/18 | 0 / 0 / 0 |
| from the endpoint of the question itself | tempo | 18/19 | 18/18 | 17/19 | 17/18 | 6 / 19 / 20 |
| from the endpoint of the question itself | openstudy | 11/12 | 17/21 | 11/12 | 17/21 | 3 / 4 / 7 |
| from the endpoint of the question itself | bucketwise | 16/17 | 18/18 | 16/17 | 18/18 | 3 / 10 / 12 |

## The way to each file

| Needed | Steps | To the lines | Way to the file |
|---|---:|---:|---:|
| t01 · data · `api/Endpoints/AuthEndpoints.cs` | 0 | – | LoginPage → checkRegistrationAvailable → GET /auth/registration-available → AuthEndpoints.CheckRegistrationAvailable |
| t02 · data · `api/Endpoints/AuthEndpoints.cs` | 0 | – | LoginPage → checkRegistrationAvailable → GET /auth/registration-available → AuthEndpoints.CheckRegistrationAvailable |
| t03 · service · `api/Services/WorkoutIntake.cs` | 2 | 3 | FileUpload → importWorkoutFile → POST /workouts/import → WorkoutsEndpoints.ImportWorkout → WorkoutsEndpoints.ProcessImportedFile → WorkoutIntake.ProcessAsync |
| t03 · data · `api/Services/WorkoutIntake.cs` | 2 | 3 | FileUpload → importWorkoutFile → POST /workouts/import → WorkoutsEndpoints.ImportWorkout → WorkoutsEndpoints.ProcessImportedFile → WorkoutIntake.ProcessAsync |
| t03 · data · `api/Services/WorkoutQueryService.cs` | 4 | 4 | FileUpload → importWorkoutFile → POST /workouts/import → WorkoutsEndpoints.ImportWorkout → WorkoutsEndpoints.ProcessImportedFile → WorkoutIntake.ProcessAsync → WorkoutIntake.PersistAsync → WorkoutQueryService.FindByHealthKitUuidAsync |
| t04 · data · `api/Endpoints/WorkoutsEndpoints.cs` | 0 | 0 | ActivitiesPageContent → workoutQueries.list → getWorkouts → GET /workouts → WorkoutsEndpoints.ListWorkouts |
| t05 · data · `api/Endpoints/ShoesEndpoints.cs` | 0 | 0 | ShoeManagementSection → shoeQueries.list → getShoes → GET /shoes → ShoesEndpoints.GetShoes |
| t05 · data · `api/Data/TempoDbContext.cs` | 1 | – | ShoeManagementSection → createShoe → POST /shoes → ShoesEndpoints.CreateShoe → TempoDbContext |
| t06 · data · `api/Endpoints/ShoesEndpoints.cs` | 0 | 0 | ShoeManagementSection → shoeQueries.list → getShoes → GET /shoes → ShoesEndpoints.GetShoes |
| t06 · data · `api/Models/Shoe.cs` | 1 | 1 | ShoeManagementSection → createShoe → POST /shoes → ShoesEndpoints.CreateShoe → Shoe |
| t07 · service · `api/Services/ShoeMileageService.cs` | 1 | 1 | ShoeManagementSection → shoeQueries.list → getShoes → GET /shoes → ShoesEndpoints.GetShoes → ShoeMileageService.GetTotalMileageAsync |
| t07 · data · `api/Services/ShoeMileageService.cs` | 1 | 1 | ShoeManagementSection → shoeQueries.list → getShoes → GET /shoes → ShoesEndpoints.GetShoes → ShoeMileageService.GetTotalMileageAsync |
| t08 · data · `api/Endpoints/AuthEndpoints.cs` | 0 | 0 | SettingsPageContent → changePassword → POST /auth/change-password → AuthEndpoints.ChangePassword |
| t08 · service · `api/Services/UserPassword.cs` | 1 | 1 | SettingsPageContent → changePassword → POST /auth/change-password → AuthEndpoints.ChangePassword → UserPassword.ApplyNewPassword |
| t08 · service · `api/Services/PasswordPolicy.cs` | 1 | 1 | SettingsPageContent → changePassword → POST /auth/change-password → AuthEndpoints.ChangePassword → PasswordPolicy.TryValidate |
| t08 · service · `api/Services/JwtService.cs` | 1 | 1 | SettingsPageContent → changePassword → POST /auth/change-password → AuthEndpoints.ChangePassword → JwtService.GenerateToken |
| t10 · service · `api/Services/WorkoutDerivations.cs` | 1 | 1 | SettingsPageContent → recalculateAllRelativeEffort → POST /workouts/recalculate-relative-effort → WorkoutsEndpoints.RecalculateRelativeEffort → WorkoutDerivations.RecomputeHeartRateZonesAsync |
| t10 · service · `api/Services/RelativeEffortService.cs` | 1 | 5 | SettingsPageContent → getQualifyingWorkoutCount → GET /workouts/recalculate-relative-effort/count → WorkoutsEndpoints.GetRecalculateRelativeEffortCount → RelativeEffortService.GetQualifyingWorkoutIdsAsync |
| t10 · data · `api/Services/RelativeEffortService.cs` | 1 | 1 | SettingsPageContent → getQualifyingWorkoutCount → GET /workouts/recalculate-relative-effort/count → WorkoutsEndpoints.GetRecalculateRelativeEffortCount → RelativeEffortService.GetQualifyingWorkoutIdsAsync |
| t13 · service · `api/Services/BestEffortService.cs` | 1 | 4 | BestEffortsChart → statsQueries.bestEfforts → getBestEfforts → GET /stats/best-efforts → StatsEndpoints.GetBestEfforts → BestEffortService.GetBestEffortsAsync |
| t13 · data · `api/Services/BestEffortService.cs` | 1 | 1 | BestEffortsChart → statsQueries.bestEfforts → getBestEfforts → GET /stats/best-efforts → StatsEndpoints.GetBestEfforts → BestEffortService.GetBestEffortsAsync |
| t14 · data · `api/Endpoints/StatsEndpoints.cs` | 0 | 0 | RelativeEffortGraph → statsQueries.relativeEffort → getRelativeEffortStats → GET /stats/relative-effort → StatsEndpoints.GetRelativeEffortStats |
| t14 · service · `api/Utils/LocalCalendar.cs` | 1 | 1 | RelativeEffortGraph → statsQueries.relativeEffort → getRelativeEffortStats → GET /stats/relative-effort → StatsEndpoints.GetRelativeEffortStats → LocalCalendar |
| o01 · service · `app/services/auth_signup.py` | 1 | 1 | Signup → useSignup → POST /api/auth/signup → signup → signup |
| o01 · data · `app/services/auth_signup.py` | 1 | 1 | Signup → useSignup → POST /api/auth/signup → signup → signup |
| o01 · service · `app/services/email.py` | 2 | 2 | Signup → useSignup → POST /api/auth/signup → signup → signup → send_email |
| o02 · service · `app/routers/auth.py` | 0 | 1 | Login → useLogin → POST /api/auth/login → login |
| o02 · service · `app/auth.py` | 1 | 1 | Login → useLogin → POST /api/auth/login → login → verify_password_for_user |
| o02 · data · `app/auth.py` | 1 | 1 | Login → useLogin → POST /api/auth/login → login → verify_password_for_user |
| o02 · data · `app/services/totp.py` | 1 | 1 | Login → useSession → GET /api/auth/session → session → get_state |
| o03 · data · `app/services/courses.py` | 2 | 2 | CourseForm → useCreateCourse → POST /api/courses → create → get_course → get_course |
| o04 · data · `app/services/tasks.py` | 2 | 2 | Tasks → useTasks → GET /api/tasks → list_ → list_tasks → list_tasks |
| o05 · data · `app/services/tasks.py` | 2 | 2 | TaskForm → useCreateTask → POST /api/tasks → create → create_task → create_task |
| o06 · service · `app/services/tasks.py` | 2 | 2 | TaskInbox → TaskForm → useCreateTask → POST /api/tasks → create → create_task → create_task |
| o06 · data · `app/services/tasks.py` | 2 | 2 | TaskInbox → TaskForm → useCreateTask → POST /api/tasks → create → create_task → create_task |
| o07 · data · `app/services/courses.py` | 2 | 2 | CourseHeader → CourseForm → useCreateCourse → POST /api/courses → create → get_course → get_course |
| o08 · data · `app/services/slots.py` | 2 | 2 | SlotForm → useCreateSlot → POST /api/schedule-slots → create → create_slot → create_slot |
| o10 · data · `app/services/lectures.py` | 2 | 2 | LecturesTab → LectureForm → useCreateLecture → POST /api/lectures → create → create_lecture → create_lecture |
| o11 · data · `app/services/events.py` | 2 | 2 | Activity → useEvents → GET /api/events → list_ → list_events → list_events |
| o12 · service · `app/routers/auth.py` | 0 | 1 | TotpCard → useSession → GET /api/auth/session → session |
| o12 · data · `app/services/totp.py` | 1 | 1 | TotpCard → useSession → GET /api/auth/session → session → get_state |
| o13 · service · `app/services/auth_signup.py` | 1 | 1 | ResetPassword → useResetPassword → POST /api/auth/reset-password → reset_password → complete_password_reset |
| o13 · data · `app/services/auth_signup.py` | 1 | 1 | ResetPassword → useResetPassword → POST /api/auth/reset-password → reset_password → complete_password_reset |
| o14 · data · `app/services/settings.py` | 2 | 2 | ThemePicker → useAppSettings → GET /api/settings → get → get_settings → get_settings |
| o15 · service · `app/services/user_secrets.py` | 1 | 1 | TelegramCard → useSecretsStatus → GET /api/settings/secrets → get_secrets → get_secrets |
| o15 · data · `app/services/user_secrets.py` | 1 | 1 | TelegramCard → useSecretsStatus → GET /api/settings/secrets → get_secrets → get_secrets |
| o15 · service · `app/services/secrets.py` | 2 | 2 | TelegramCard → useUpdateSecrets → PATCH /api/settings/secrets → patch_secrets → update_secrets → encrypt |

## What is not reached

| Needed | Not reached | Why | Linked to from |
|---|---:|---:|---:|
| t01 · data · `api/Endpoints/AuthEndpoints.cs` | the lines | *Open call:* the page calls `register`, which it has from `useAuth()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`AuthContext.tsx`). The file is reached through another endpoint (`GET /auth/registration-available`). | `Program.cs::<module>` |
| t01 · service · `api/Services/PasswordPolicy.cs` | the file | *Open call:* the page calls `register`, which it has from `useAuth()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`AuthContext.tsx`). | `ResetPasswordCommand.cs::ResetPasswordCommand.ExecuteAsync`, `AuthEndpoints.cs::AuthEndpoints.Register`, `AuthEndpoints.cs::AuthEndpoints.ChangePassword` |
| t01 · service · `api/Services/PasswordService.cs` | the file | *Open call:* the page calls `register`, which it has from `useAuth()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`AuthContext.tsx`). | `AuthEndpoints.cs::AuthEndpoints.Register`, `AuthEndpoints.cs::AuthEndpoints.Login`, `AuthEndpoints.cs::AuthEndpoints.ChangePassword`, `ApiKeyService.cs::ApiKeyService.VerifyApiKeyAgainstStoredHash` and 1 more |
| t01 · service · `api/Services/JwtService.cs` | the file | *Open call:* the page calls `register`, which it has from `useAuth()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`AuthContext.tsx`). It then calls `login`, and the token is made behind `POST /auth/login`. | `AuthEndpoints.cs::AuthEndpoints.Login`, `AuthEndpoints.cs::AuthEndpoints.ChangePassword` |
| t02 · data · `api/Endpoints/AuthEndpoints.cs` | the lines | *Open call:* the page calls `login`, which it has from `useAuth()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`AuthContext.tsx`). The file is reached through another endpoint (`GET /auth/registration-available`). | `Program.cs::<module>` |
| t02 · service · `api/Services/JwtService.cs` | the file | *Open call:* the page calls `login`, which it has from `useAuth()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`AuthContext.tsx`). | `AuthEndpoints.cs::AuthEndpoints.Login`, `AuthEndpoints.cs::AuthEndpoints.ChangePassword` |
| t02 · service · `api/Services/PasswordService.cs` | the file | *Open call:* the page calls `login`, which it has from `useAuth()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`AuthContext.tsx`). | `AuthEndpoints.cs::AuthEndpoints.Register`, `AuthEndpoints.cs::AuthEndpoints.Login`, `AuthEndpoints.cs::AuthEndpoints.ChangePassword`, `ApiKeyService.cs::ApiKeyService.VerifyApiKeyAgainstStoredHash` and 1 more |
| t05 · data · `api/Data/TempoDbContext.cs` | the lines | *Framework:* the lines are the foreign key in `OnModelCreating`. Entity Framework calls that method, no code of the repository does. The class around it is reached. | `TempoDbContextFactory.cs::TempoDbContextFactory.CreateDbContext`, `WorkoutQueryService.cs::WorkoutQueryService.FindByHealthKitUuidAsync`, `ShoeMileageService.cs::ShoeMileageService.GetTotalMileageAsync`, `WorkoutQueryService.cs::WorkoutQueryService.FindByExternalIdentityAsync` and 139 more |
| t09 · service · `api/Services/WorkoutCropService.cs` | the file | *Open call:* the dialog calls `onConfirm`, a function that the component around it hands in (`WorkoutDetailHeader`). A property has no target. | `WorkoutsEndpoints.cs::WorkoutsEndpoints.CropWorkout` |
| t09 · data · `api/Services/WorkoutCropService.cs` | the file | *Open call:* the dialog calls `onConfirm`, a function that the component around it hands in (`WorkoutDetailHeader`). A property has no target. | `WorkoutsEndpoints.cs::WorkoutsEndpoints.CropWorkout` |
| t09 · service · `api/Services/TrackPointRehydration.cs` | the file | *Open call:* the dialog calls `onConfirm`, a function that the component around it hands in (`WorkoutDetailHeader`). A property has no target. | `SplitRecalculationService.cs::SplitRecalculationService.RecalculateSplitsForWorkoutAsync`, `WorkoutCropService.cs::WorkoutCropService.CropWorkoutAsync` |
| t09 · service · `api/Services/TrackGeometry.cs` | the file | *Open call:* the dialog calls `onConfirm`, a function that the component around it hands in (`WorkoutDetailHeader`). A property has no target. | `WorkoutsEndpoints.cs::WorkoutsEndpoints.LoadListRouteGeoJsonAsync`, `WorkoutsEndpoints.cs::WorkoutsEndpoints.DeserializeListRoute`, `RoutePreviewBackfillService.cs::RoutePreviewBackfillService.RunAsync`, `SplitRecalculationService.cs::SplitRecalculationService.RecalculateSplitsForWorkoutAsync` and 3 more |
| t11 · data · `api/Endpoints/SettingsEndpoints.cs` | the file | *Open call:* the page calls `setUnitPreference`, which it has from `useSettings()`. The function is part of the value of a React context, so the call has no target; the request is made in the provider (`settings.tsx`). | `Program.cs::<module>` |
| t12 · data · `api/Endpoints/StatsEndpoints.cs` | the file | *No link:* the first `ui` place is `RecapTiles`, which is handed its data by the component that shows it. The request is made in `WeeklyRecapCard`; the link leads from there to the part, not back. | `Program.cs::<module>` |
| t15 · service · `api/Services/ThresholdSuggestionService.cs` | the file | *No link:* the first `ui` place is `ThresholdsForm`, which is handed its data by the component that shows it. The request is made in `ThresholdsSection` through `useThresholds`; the link leads from there to the part, not back. | `SettingsEndpoints.cs::SettingsEndpoints.BuildThresholdsDocumentAsync` |
| t15 · data · `api/Services/BestEffortService.cs` | the file | *No link:* the first `ui` place is `ThresholdsForm`, which is handed its data by the component that shows it. The request is made in `ThresholdsSection` through `useThresholds`; the link leads from there to the part, not back. | `StatsEndpoints.cs::StatsEndpoints.GetBestEfforts`, `StatsEndpoints.cs::StatsEndpoints.RecalculateBestEfforts`, `WorkoutsEndpoints.cs::WorkoutsEndpoints.ListWorkouts`, `WorkoutsEndpoints.cs::WorkoutsEndpoints.GetWorkout` and 3 more |
| t15 · service · `api/Services/DanielsVdot.cs` | the file | *No link:* the first `ui` place is `ThresholdsForm`, which is handed its data by the component that shows it. The request is made in `ThresholdsSection` through `useThresholds`; the link leads from there to the part, not back. | `ThresholdSuggestionService.cs::ThresholdSuggestionService.GetSuggestionAsync` |
| o07 · service · `app/services/dashboard.py` | the file | *No link:* the lines answer the second half of the question. Saving makes the stored answers of the front end invalid, and the dashboard asks again (`GET /api/dashboard`); the component that saves makes no such request. | `dashboard.py::get_dashboard_summary` |
| o07 · data · `migrations/20260925000001_courses_archived.sql` | the file | *Adapter:* `.sql` files are kept as sections and are not in the graph. | nothing |
| o09 · service · `app/services/fall_behind.py` | the file | *No link:* the first `ui` place is `FallBehindInline`, which is handed its data by the component that shows it. The request is made in `CourseDetail` through `useDashboard`; the link leads from there to the part, not back. | `dashboard.py::get_dashboard_summary` |
| o09 · service · `app/services/dashboard.py` | the file | *No link:* the first `ui` place is `FallBehindInline`, which is handed its data by the component that shows it. The request is made in `CourseDetail` through `useDashboard`; the link leads from there to the part, not back. | `dashboard.py::get_dashboard_summary` |
| o09 · data · `app/services/study_topics.py` | the file | *No link:* the first `ui` place is `FallBehindInline`, which is handed its data by the component that shows it. The request is made in `CourseDetail` through `useDashboard`; the link leads from there to the part, not back. | `study_topics.py::list_study_topics`, `study_topics.py::create_study_topic`, `study_topics.py::update_study_topic`, `study_topics.py::delete_study_topic` and 2 more |
| o09 · data · `app/services/slots.py` | the file | *No link:* the first `ui` place is `FallBehindInline`, which is handed its data by the component that shows it. The request is made in `CourseDetail` through `useDashboard`; the link leads from there to the part, not back. | `slots.py::list_slots`, `slots.py::create_slot`, `slots.py::update_slot`, `slots.py::delete_slot` and 1 more |
| o10 · data · `migrations/00000000000000_baseline.sql` | the file | *Adapter:* `.sql` files are kept as sections and are not in the graph. | nothing |
| o11 · data · `migrations/20260516020007_events_trigger_user_id.sql` | the file | *Adapter:* `.sql` files are kept as sections and are not in the graph. | nothing |
| o11 · data · `app/services/storage.py` | the file | *No link:* the lines write the entries that the endpoint reads. The two meet only in the table `events`. | `files.py::list_files`, `files.py::list_recursive`, `files.py::download`, `files.py::exists` and 10 more |

`bucketwise`, all 35 places: *Adapter:* there is none for Express, so no call finds an endpoint (`no_endpoints`). With the endpoints given by hand (the last walk above) all but one are reached; `refresh-token.use-case.ts` (b14) is behind another request, the one that renews the token.
