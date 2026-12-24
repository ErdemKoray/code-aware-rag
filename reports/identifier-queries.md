# Identifier queries: dense and sparse side by side

The top 5 of each channel for queries that are a single identifier of the FastAPI clone. Dense is the vector search, sparse the word search (BM25 over code tokens); neither is combined with the other.

## `OAuth2PasswordBearer`

| Rank | Dense | Sparse |
|---:|---|---|
| 1 | `fastapi/security/oauth2.py:433-440` OAuth2PasswordBearer [class_header] | `tests/test_security_oauth2_password_bearer_optional_description.py:1-12` <module> [module] (test) |
| 2 | `tests/test_security_oauth2_password_bearer_optional.py:1-8` <module> [module] (test) | `fastapi/security/oauth2.py:433-440` OAuth2PasswordBearer [class_header] |
| 3 | `tests/test_security_oauth2_password_bearer_optional_description.py:1-12` <module> [module] (test) | `tests/test_dependency_paramless.py:1-12` <module> [module] (test) |
| 4 | `fastapi/security/oauth2.py:547-551` OAuth2AuthorizationCodeBearer [class_header] | `tests/test_security_oauth2_password_bearer_optional_description.py:43-75` test_openapi_schema [function] (test) |
| 5 | `fastapi/security/oauth2.py:1-11` <module> [module] | `tests/test_security_oauth2_password_bearer_optional.py:1-8` <module> [module] (test) |

## `solve_dependencies`

| Rank | Dense | Sparse |
|---:|---|---|
| 1 | `fastapi/dependencies/utils.py:619-680` solve_dependencies [function] | `fastapi/routing.py:2259-2299` _FrontendRouteGroup._solve_dependencies [method] |
| 2 | `fastapi/dependencies/utils.py:586-618` solve_dependencies [function] | `fastapi/dependencies/utils.py:586-618` solve_dependencies [function] |
| 3 | `fastapi/dependencies/utils.py:681-731` solve_dependencies [function] | `fastapi/routing.py:787-831` get_websocket_app [function] |
| 4 | `fastapi/routing.py:2259-2299` _FrontendRouteGroup._solve_dependencies [method] | `fastapi/routing.py:438-510` get_request_handler [function] |
| 5 | `tests/test_dependency_class.py:44-48` <module> [module] (test) | `fastapi/dependencies/utils.py:619-680` solve_dependencies [function] |

## `dependency_overrides`

| Rank | Dense | Sparse |
|---:|---|---|
| 1 | `tests/test_dependency_security_overrides.py:55-63` test_override_security [function] (test) | `tests/test_dependency_security_overrides.py:44-52` test_override_data [function] (test) |
| 2 | `tests/test_dependency_security_overrides.py:44-52` test_override_data [function] (test) | `tests/test_dependency_security_overrides.py:55-63` test_override_security [function] (test) |
| 3 | `tests/test_dependency_overrides.py:234-249` test_override_with_sub__main_depends_q_foo [function] (test) | `tests/test_dependency_overrides.py:296-301` test_override_with_sub_decorator_depends_k_bar [function] (test) |
| 4 | `tests/test_dependency_overrides.py:216-231` test_override_with_sub_main_depends [function] (test) | `tests/test_dependency_overrides.py:252-257` test_override_with_sub_main_depends_k_bar [function] (test) |
| 5 | `tests/test_dependency_overrides.py:278-293` test_override_with_sub_decorator_depends_q_foo [function] (test) | `tests/test_dependency_overrides.py:340-345` test_override_with_sub_router_depends_k_bar [function] (test) |

## `RequestValidationError`

| Rank | Dense | Sparse |
|---:|---|---|
| 1 | `fastapi/exceptions.py:212-212` RequestValidationError [class_header] | `tests/test_validation_error_context.py:32-36` request_validation_handler [function] (test) |
| 2 | `tests/test_tutorial/test_using_request_directly/test_tutorial001.py:67-117` test_openapi [function] (test) | `fastapi/exceptions.py:212-212` RequestValidationError [class_header] |
| 3 | `fastapi/exceptions.py:213-221` RequestValidationError.__init__ [method] | `tests/test_validation_error_context.py:162-168` test_validation_error_with_no_context [function] (test) |
| 4 | `tests/test_validation_error_context.py:1-8` <module> [module] (test) | `tests/test_validation_error_context.py:154-159` test_validation_error_with_only_path [function] (test) |
| 5 | `tests/test_tutorial/test_server_sent_events/test_tutorial004.py:115-164` test_openapi_schema [function] (test) | `tests/test_exception_handlers.py:20-28` <module> [module] (test) |

## `jsonable_encoder`

| Rank | Dense | Sparse |
|---:|---|---|
| 1 | `fastapi/encoders.py:219-280` jsonable_encoder [function] | `tests/test_jsonable_encoder.py:125-131` test_encode_dataclass [function] (test) |
| 2 | `fastapi/encoders.py:281-366` jsonable_encoder [function] | `tests/test_jsonable_encoder.py:75-84` test_encode_dict [function] (test) |
| 3 | `tests/test_jsonable_encoder.py:1-15` <module> [module] (test) | `tests/test_jsonable_encoder.py:187-202` test_encode_model_with_default [function] (test) |
| 4 | `tests/test_jsonable_encoder.py:112-122` test_encode_dictable [function] (test) | `tests/test_jsonable_encoder.py:99-109` test_encode_class [function] (test) |
| 5 | `tests/test_jsonable_encoder.py:330-345` test_encode_color [function] (test) | `tests/test_jsonable_encoder.py:112-122` test_encode_dictable [function] (test) |

`(test)` marks a chunk of a test file.
