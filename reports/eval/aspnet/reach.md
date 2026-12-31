# From the endpoint to the files behind it: tempo

Made by `python -m coderag.eval.reach` from the symbol graph; no search, no model. The start is the method that answers the endpoint a question of the cross-stack golden set names. 15 questions, 37 files (a file is counted once for each question and layer that needs it). Step 0 is the file of the endpoint itself.

Endpoints found in the graph: 15 of 15.

## Following calls

Files reached, by the number of steps:

| Layer | ≤ 0 | ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 |
|---|---:|---:|---:|---:|---:|
| service | 0/19 (0%) | 13/19 (68%) | 17/19 (89%) | 18/19 (95%) | 18/19 (95%) |
| data | 9/18 (50%) | 14/18 (78%) | 15/18 (83%) | 16/18 (89%) | 17/18 (94%) |

Places reached: a definition that holds the required lines:

| Layer | ≤ 0 | ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 | ≤ 5 |
|---|---:|---:|---:|---:|---:|---:|
| service | 0/19 (0%) | 11/19 (58%) | 14/19 (74%) | 16/19 (84%) | 16/19 (84%) | 17/19 (89%) |
| data | 8/18 (44%) | 14/18 (78%) | 14/18 (78%) | 16/18 (89%) | 17/18 (94%) | 17/18 (94%) |

All the files that are reached, needed or not:

| Steps | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Files, median (range) | 1 (1–1) | 4 (2–8) | 5 (3–13) | 5 (3–16) | 5 (3–21) | 5 (3–24) | 5 (3–31) |

## Following calls and data

Files reached, by the number of steps:

| Layer | ≤ 0 | ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 |
|---|---:|---:|---:|---:|---:|
| service | 0/19 (0%) | 13/19 (68%) | 17/19 (89%) | 18/19 (95%) | 18/19 (95%) |
| data | 9/18 (50%) | 15/18 (83%) | 16/18 (89%) | 17/18 (94%) | 18/18 (100%) |

Places reached: a definition that holds the required lines:

| Layer | ≤ 0 | ≤ 1 | ≤ 2 | ≤ 3 | ≤ 4 | ≤ 5 |
|---|---:|---:|---:|---:|---:|---:|
| service | 0/19 (0%) | 11/19 (58%) | 14/19 (74%) | 16/19 (84%) | 16/19 (84%) | 17/19 (89%) |
| data | 8/18 (44%) | 14/18 (78%) | 14/18 (78%) | 16/18 (89%) | 17/18 (94%) | 17/18 (94%) |

All the files that are reached, needed or not:

| Steps | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Files, median (range) | 1 (1–1) | 6 (2–10) | 19 (6–28) | 20 (17–30) | 20 (17–34) | 20 (17–35) | 20 (17–40) |

## The way to each file

| Needed | Steps | To the lines | Way to the file |
|---|---:|---:|---:|
| t01 · data · `api/Endpoints/AuthEndpoints.cs` | 0 | 0 | AuthEndpoints.Register |
| t01 · service · `api/Services/PasswordPolicy.cs` | 1 | 1 | AuthEndpoints.Register → PasswordPolicy.TryValidate |
| t01 · service · `api/Services/PasswordService.cs` | 1 | 1 | AuthEndpoints.Register → PasswordService.HashPassword |
| t01 · service · `api/Services/JwtService.cs` | – | – | – |
| t02 · data · `api/Endpoints/AuthEndpoints.cs` | 0 | 0 | AuthEndpoints.Login |
| t02 · service · `api/Services/JwtService.cs` | 1 | 1 | AuthEndpoints.Login → JwtService.GenerateToken |
| t02 · service · `api/Services/PasswordService.cs` | 1 | 1 | AuthEndpoints.Login → PasswordService.VerifyPassword |
| t03 · service · `api/Services/WorkoutIntake.cs` | 2 | 3 | WorkoutsEndpoints.ImportWorkout → WorkoutsEndpoints.ProcessImportedFile → WorkoutIntake.ProcessAsync |
| t03 · data · `api/Services/WorkoutIntake.cs` | 2 | 3 | WorkoutsEndpoints.ImportWorkout → WorkoutsEndpoints.ProcessImportedFile → WorkoutIntake.ProcessAsync |
| t03 · data · `api/Services/WorkoutQueryService.cs` | 4 | 4 | WorkoutsEndpoints.ImportWorkout → WorkoutsEndpoints.ProcessImportedFile → WorkoutIntake.ProcessAsync → WorkoutIntake.PersistAsync → WorkoutQueryService.FindByHealthKitUuidAsync |
| t04 · data · `api/Endpoints/WorkoutsEndpoints.cs` | 0 | 0 | WorkoutsEndpoints.ListWorkouts |
| t05 · data · `api/Endpoints/ShoesEndpoints.cs` | 0 | 0 | ShoesEndpoints.DeleteShoe |
| t05 · data · `api/Data/TempoDbContext.cs` | 1 | – | ShoesEndpoints.DeleteShoe → TempoDbContext |
| t06 · data · `api/Endpoints/ShoesEndpoints.cs` | 0 | 0 | ShoesEndpoints.CreateShoe |
| t06 · data · `api/Models/Shoe.cs` | 1 | 1 | ShoesEndpoints.CreateShoe → Shoe |
| t07 · service · `api/Services/ShoeMileageService.cs` | 1 | 1 | ShoesEndpoints.GetShoes → ShoeMileageService.GetTotalMileageAsync |
| t07 · data · `api/Services/ShoeMileageService.cs` | 1 | 1 | ShoesEndpoints.GetShoes → ShoeMileageService.GetTotalMileageAsync |
| t08 · data · `api/Endpoints/AuthEndpoints.cs` | 0 | 0 | AuthEndpoints.ChangePassword |
| t08 · service · `api/Services/UserPassword.cs` | 1 | 1 | AuthEndpoints.ChangePassword → UserPassword.ApplyNewPassword |
| t08 · service · `api/Services/PasswordPolicy.cs` | 1 | 1 | AuthEndpoints.ChangePassword → PasswordPolicy.TryValidate |
| t08 · service · `api/Services/JwtService.cs` | 1 | 1 | AuthEndpoints.ChangePassword → JwtService.GenerateToken |
| t09 · service · `api/Services/WorkoutCropService.cs` | 1 | 1 | WorkoutsEndpoints.CropWorkout → WorkoutCropService.CropWorkoutAsync |
| t09 · data · `api/Services/WorkoutCropService.cs` | 1 | 1 | WorkoutsEndpoints.CropWorkout → WorkoutCropService.CropWorkoutAsync |
| t09 · service · `api/Services/TrackPointRehydration.cs` | 2 | 2 | WorkoutsEndpoints.CropWorkout → WorkoutCropService.CropWorkoutAsync → TrackPointRehydration.Rehydrate |
| t09 · service · `api/Services/TrackGeometry.cs` | 2 | 2 | WorkoutsEndpoints.CropWorkout → WorkoutCropService.CropWorkoutAsync → TrackGeometry.Derive |
| t10 · service · `api/Services/WorkoutDerivations.cs` | 1 | 1 | WorkoutsEndpoints.RecalculateRelativeEffort → WorkoutDerivations.RecomputeHeartRateZonesAsync |
| t10 · service · `api/Services/RelativeEffortService.cs` | 1 | 5 | WorkoutsEndpoints.RecalculateRelativeEffort → RelativeEffortService.GetQualifyingWorkoutIdsAsync |
| t10 · data · `api/Services/RelativeEffortService.cs` | 1 | 1 | WorkoutsEndpoints.RecalculateRelativeEffort → RelativeEffortService.GetQualifyingWorkoutIdsAsync |
| t11 · data · `api/Endpoints/SettingsEndpoints.cs` | 0 | 0 | SettingsEndpoints.UpdateUnitPreference |
| t12 · data · `api/Endpoints/StatsEndpoints.cs` | 0 | 1 | StatsEndpoints.GetWeeklyRecap |
| t13 · service · `api/Services/BestEffortService.cs` | 1 | – | StatsEndpoints.GetBestEfforts → BestEffortService.GetBestEffortsAsync |
| t13 · data · `api/Services/BestEffortService.cs` | 1 | 1 | StatsEndpoints.GetBestEfforts → BestEffortService.GetBestEffortsAsync |
| t14 · data · `api/Endpoints/StatsEndpoints.cs` | 0 | 0 | StatsEndpoints.GetRelativeEffortStats |
| t14 · service · `api/Utils/LocalCalendar.cs` | 1 | 1 | StatsEndpoints.GetRelativeEffortStats → LocalCalendar |
| t15 · service · `api/Services/ThresholdSuggestionService.cs` | 2 | 2 | SettingsEndpoints.GetThresholds → SettingsEndpoints.BuildThresholdsDocumentAsync → ThresholdSuggestionService.GetSuggestionAsync |
| t15 · data · `api/Services/BestEffortService.cs` | 3 | 3 | SettingsEndpoints.GetThresholds → SettingsEndpoints.BuildThresholdsDocumentAsync → ThresholdSuggestionService.GetSuggestionAsync → BestEffortService.GetBestEffortsAsync |
| t15 · service · `api/Services/DanielsVdot.cs` | 3 | 3 | SettingsEndpoints.GetThresholds → SettingsEndpoints.BuildThresholdsDocumentAsync → ThresholdSuggestionService.GetSuggestionAsync → DanielsVdot.Vdot |

## What is not reached

| Needed | Not reached | Why | Linked to from |
|---|---:|---:|---:|
| t01 · service · `api/Services/JwtService.cs` | the file | *No link:* `Register` makes no token: the page calls `login` after `register` (`AuthContext.tsx`), and the token is made behind `POST /auth/login`. The way leads through the front end. | `AuthEndpoints.cs::AuthEndpoints.Login`, `AuthEndpoints.cs::AuthEndpoints.ChangePassword` |
| t05 · data · `api/Data/TempoDbContext.cs` | the lines | *Framework:* the lines are the foreign key in `OnModelCreating`. Entity Framework calls that method, no code of the repository does. The class around it is reached in one step. | `TempoDbContextFactory.cs::TempoDbContextFactory.CreateDbContext`, `WorkoutQueryService.cs::WorkoutQueryService.FindByHealthKitUuidAsync`, `ShoeMileageService.cs::ShoeMileageService.GetTotalMileageAsync`, `WorkoutQueryService.cs::WorkoutQueryService.FindByExternalIdentityAsync` and 139 more |
| t13 · service · `api/Services/BestEffortService.cs` | the lines | *No link:* the lines are the calculation. `GetBestEfforts` reads the stored results; they are calculated when a workout is imported and behind `POST /stats/best-efforts/recalculate`. The two meet only in the stored entity. | `StatsEndpoints.cs::StatsEndpoints.GetBestEfforts`, `StatsEndpoints.cs::StatsEndpoints.RecalculateBestEfforts`, `WorkoutsEndpoints.cs::WorkoutsEndpoints.ListWorkouts`, `WorkoutsEndpoints.cs::WorkoutsEndpoints.GetWorkout` and 3 more |
