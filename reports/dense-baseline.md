# Dense retrieval baseline

The 15 golden questions asked of the dense index alone: no sparse search, no rerank, no query rewriting. A question is *found* when a chunk of an expected file is among the top 10.

- Repository: `fastapi@f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007`
- Embedding model: `voyage-code-3`; points in the index: 5604

## Summary

| Measure | Result |
|---|---|
| Expected file in top 1 | 11/15 (73%) |
| Expected file in top 3 | 11/15 (73%) |
| Expected file in top 5 | 11/15 (73%) |
| Expected file in top 10 | 13/15 (87%) |
| Mean reciprocal rank of the first expected file | 0.752 |
| Expected symbol or lines in top 10 | 12/15 (80%) |
| Every expected file in top 10 | 9/15 (60%) |

### By question type

| Type | Questions | File in top 10 |
|---|---:|---:|
| definition | 3 | 3 |
| dependencies | 3 | 3 |
| flow | 3 | 2 |
| how_it_works | 3 | 3 |
| multi_file | 3 | 2 |

## Questions

`File rank` is the rank of the first chunk of an expected file, `Files` the expected files found in the top 10 out of those expected, `Place rank` the rank of the first chunk that overlaps an expected line range (or is an expected symbol).

| Id | Type | File rank | Files | Place rank | Question |
|---|---|---:|---:|---:|---|
| g01 | definition | 1 | 1/1 | 1 | Where is the container class defined that records everything FastAPI learns a... |
| g02 | definition | 1 | 1/1 | 1 | Which helper decides whether a response with a given status code is allowed t... |
| g03 | definition | 6 | 1/1 | 6 | Where is SecurityScopes defined and what attributes does an instance expose? |
| g04 | how_it_works | 1 | 1/2 | 1 | How does OAuth2PasswordBearer pull the token out of a request, and what does ... |
| g05 | how_it_works | 1 | 1/1 | 1 | How does FastAPI decide, for each parameter of a path operation function, whe... |
| g06 | how_it_works | 1 | 1/1 | 2 | For a dependency that uses yield, what does the scope argument of Depends cha... |
| g07 | flow | 1 | 1/2 | 1 | Walk through what happens inside a path operation from the moment a JSON POST... |
| g08 | flow | - | 0/4 | - | What is the path from a request failing parameter validation to the client re... |
| g09 | flow | 1 | 1/3 | - | When I write @app.get("/items") above a function, what chain of calls registe... |
| g10 | dependencies | 1 | 1/1 | 1 | Which dependencies does the endpoint that opts out of caching declare, and do... |
| g11 | dependencies | 1 | 1/1 | 1 | What changes for an endpoint that lists Security(process_auth) in its decorat... |
| g12 | dependencies | 9 | 1/1 | 9 | If an APIRouter is created with dependencies, included into an app with more ... |
| g13 | multi_file | 1 | 4/4 | 1 | Two sub-modules each define a compute endpoint taking two body fields; how ar... |
| g14 | multi_file | - | 0/3 | - | When a test sets app.dependency_overrides[original] = replacement, how does t... |
| g15 | multi_file | 1 | 1/2 | 1 | How is /openapi.json served so that a per-request root_path shows up in serve... |

## Hits per question

### g01: expected file at rank 1

Where is the container class defined that records everything FastAPI learns about an endpoint's inputs (path, query, header, cookie and body fields, plus its sub-dependencies and scopes)?

Expected: `fastapi/dependencies/models.py`

```
*  1  0.7015  fastapi/dependencies/models.py:31-51  Dependant  [class]
   2  0.6683  fastapi/openapi/utils.py:88-96  _OpenAPIDependencyData  [class]
   3  0.6493  fastapi/dependencies/utils.py:374-378  ParamDetails  [class]
   4  0.6412  fastapi/dependencies/utils.py:271-347  get_dependant  [function]
   5  0.6313  fastapi/params.py:745-749  Depends  [class]
*  6  0.6307  fastapi/dependencies/models.py:54-55  <module>  [module]
   7  0.6269  fastapi/dependencies/utils.py:169-195  get_flat_params  [function]
   8  0.6262  fastapi/dependencies/utils.py:681-731  solve_dependencies  [function]
*  9  0.6196  fastapi/dependencies/models.py:1-15  <module>  [module]
  10  0.6076  fastapi/dependencies/utils.py:577-583  SolvedDependency  [class]
```

### g02: expected file at rank 1

Which helper decides whether a response with a given status code is allowed to carry a body, and which codes does it rule out?

Expected: `fastapi/utils.py`

```
*  1  0.6602  fastapi/utils.py:26-40  is_body_allowed_for_status_code  [function]
   2  0.5828  tests/test_response_code_no_body.py:41-45  test_get_response  [function]
   3  0.5741  tests/test_starlette_exception.py:68-71  test_no_body_status_code_exception_handlers  [function]
   4  0.5445  tests/test_starlette_exception.py:74-77  test_no_body_status_code_with_detail_exception_handlers  [function]
   5  0.5122  tests/test_response_code_no_body.py:23-30  a  [function]
   6  0.5053  tests/test_response_code_no_body.py:1-7  <module>  [module]
   7  0.5015  tests/test_response_code_no_body.py:33-35  b  [function]
   8  0.4858  tests/test_starlette_exception.py:27-29  no_body_status_code_with_detail_exception  [function]
   9  0.4819  tests/test_starlette_exception.py:22-24  no_body_status_code_exception  [function]
  10  0.4790  fastapi/exception_handlers.py:11-17  http_exception_handler  [function]
```

### g03: expected file at rank 6

Where is SecurityScopes defined and what attributes does an instance expose?

Expected: `fastapi/security/oauth2.py`

```
   1  0.5761  fastapi/params.py:752-754  Security  [class]
   2  0.5759  tests/test_security_scopes_dont_propagate.py:28-32  get_scopes  [function]
   3  0.5685  tests/test_security_scopes_dont_propagate.py:10-11  security1  [function]
   4  0.5653  tests/test_security_scopes_dont_propagate.py:14-15  security2  [function]
   5  0.5642  tests/test_dependency_security_overrides.py:8-9  get_user  [function]
*  6  0.5453  fastapi/security/oauth2.py:653-664  SecurityScopes  [class_header]
   7  0.5403  tests/test_dependency_security_overrides.py:12-13  get_user_override  [function]
*  8  0.5384  fastapi/security/oauth2.py:666-693  SecurityScopes.__init__  [method]
   9  0.5323  tests/test_security_scopes.py:1-5  <module>  [module]
  10  0.5231  tests/test_dependency_paramless.py:35-40  get_parameterless_with_scopes  [function]
```

### g04: expected file at rank 1

How does OAuth2PasswordBearer pull the token out of a request, and what does it do when the Authorization header is missing or is not a bearer one?

Expected: `fastapi/security/oauth2.py`, `fastapi/security/utils.py`

```
*  1  0.7331  fastapi/security/oauth2.py:536-544  OAuth2PasswordBearer.__call__  [method]
*  2  0.6844  fastapi/security/oauth2.py:642-650  OAuth2AuthorizationCodeBearer.__call__  [method]
*  3  0.6682  fastapi/security/oauth2.py:423-430  OAuth2.__call__  [method]
*  4  0.6667  fastapi/security/oauth2.py:433-440  OAuth2PasswordBearer  [class_header]
   5  0.6566  fastapi/security/http.py:303-316  HTTPBearer.__call__  [method]
   6  0.6353  tests/test_security_oauth2_password_bearer_optional.py:1-8  <module>  [module]
   7  0.6290  tests/test_security_oauth2_password_bearer_optional_description.py:1-12  <module>  [module]
*  8  0.6234  fastapi/security/oauth2.py:442-534  OAuth2PasswordBearer.__init__  [method]
*  9  0.6108  fastapi/security/oauth2.py:547-551  OAuth2AuthorizationCodeBearer  [class_header]
  10  0.5998  fastapi/security/open_id_connect_url.py:87-94  OpenIdConnect.__call__  [method]
```

### g05: expected file at rank 1

How does FastAPI decide, for each parameter of a path operation function, whether it is a path parameter, a query parameter, a body field or a dependency?

Expected: `fastapi/dependencies/utils.py`

```
*  1  0.7574  fastapi/dependencies/utils.py:473-547  analyze_param  [function]
*  2  0.7534  fastapi/dependencies/utils.py:381-471  analyze_param  [function]
*  3  0.7358  fastapi/dependencies/utils.py:550-563  add_param_to_fields  [function]
*  4  0.7333  fastapi/dependencies/utils.py:271-347  get_dependant  [function]
   5  0.7323  fastapi/dependencies/models.py:31-51  Dependant  [class]
   6  0.7248  fastapi/routing.py:888-902  _build_dependant_with_parameterless_dependencies  [function]
*  7  0.7138  fastapi/dependencies/utils.py:681-731  solve_dependencies  [function]
*  8  0.7057  fastapi/dependencies/utils.py:350-371  add_non_field_param_to_dependency  [function]
*  9  0.7011  fastapi/dependencies/utils.py:374-378  ParamDetails  [class]
* 10  0.6991  fastapi/dependencies/utils.py:147-154  _get_flat_body_params  [function]
```

### g06: expected file at rank 1

For a dependency that uses yield, what does the scope argument of Depends change about when its cleanup runs if the endpoint returns a StreamingResponse?

Expected: `tests/test_dependency_yield_scope.py`

```
*  1  0.7869  tests/test_dependency_yield_scope.py:1-8  <module>  [module]
*  2  0.7596  tests/test_dependency_yield_scope.py:79-84  function_scope  [function]
*  3  0.7513  tests/test_dependency_yield_scope.py:87-92  request_scope  [function]
   4  0.7510  tests/test_dependency_after_yield_streaming.py:1-8  <module>  [module]
*  5  0.7493  tests/test_dependency_yield_scope.py:127-134  get_regular_function_scope  [function]
*  6  0.7427  tests/test_dependency_yield_scope.py:95-104  get_stream_session  [function]
*  7  0.7313  tests/test_dependency_yield_scope.py:117-124  get_named_function_scope  [function]
*  8  0.7273  tests/test_dependency_yield_scope.py:137-149  <module>  [module]
*  9  0.7195  tests/test_dependency_yield_scope.py:107-114  get_sub  [function]
  10  0.7121  tests/test_telemetry/test_http.py:302-328  test_stream_completes_before_background_and_cleanup  [function]
```

### g07: expected file at rank 1

Walk through what happens inside a path operation from the moment a JSON POST body arrives until the Response object is built from the endpoint's return value.

Expected: `fastapi/routing.py`, `fastapi/dependencies/utils.py`

```
*  1  0.6442  fastapi/routing.py:438-510  get_request_handler  [function]
*  2  0.6284  fastapi/routing.py:726-784  get_request_handler  [function]
   3  0.6086  tests/benchmarks/test_general_performance.py:201-211  _bench_post_json  [function]
   4  0.6006  tests/test_modules_same_name_body/test_main.py:10-17  test_post  [function]
   5  0.5948  tests/test_generate_unique_id_function.py:1234-1303  test_app_path_operation_overrides_generate_unique_id  [function]
   6  0.5904  tests/test_generate_unique_id_function.py:1018-1087  test_router_path_operation_overrides_generate_unique_id  [function]
   7  0.5850  tests/test_generate_unique_id_function.py:102-170  test_top_level_generate_unique_id  [function]
   8  0.5843  tests/test_generate_unique_id_function.py:520-589  test_router_include_overrides_generate_unique_id  [function]
   9  0.5825  tests/test_generate_unique_id_function.py:735-802  test_subrouter_top_level_include_overrides_generate_unique_id  [function]
  10  0.5825  tests/test_modules_same_name_body/test_main.py:20-26  test_post_invalid  [function]
```

### g08: NOT found in top 10

What is the path from a request failing parameter validation to the client receiving a 422 JSON error, and where is the handler for that error registered?

Expected: `fastapi/routing.py`, `fastapi/exceptions.py`, `fastapi/exception_handlers.py`, `fastapi/applications.py`

```
   1  0.5624  tests/test_tutorial/test_handling_errors/test_tutorial005.py:9-22  test_post_validation_error  [function]
   2  0.5609  tests/test_additional_responses_custom_validationerror.py:23-29  a  [function]
   3  0.5538  tests/test_tutorial/test_query_params/test_tutorial003.py:103-154  test_openapi_schema  [function]
   4  0.5528  tests/test_tutorial/test_server_sent_events/test_tutorial004.py:115-164  test_openapi_schema  [function]
   5  0.5502  tests/test_additional_properties_bool.py:28-30  test_call_invalid  [function]
   6  0.5494  tests/test_tutorial/test_cookie_param_models/test_tutorial002.py:132-181  test_openapi_schema  [function]
   7  0.5474  tests/test_tutorial/test_path_params_numeric_validations/test_tutorial006.py:163-226  test_openapi_schema  [function]
   8  0.5470  tests/test_tutorial/test_header_param_models/test_tutorial002.py:147-204  test_openapi_schema  [function]
   9  0.5432  tests/test_tutorial/test_query_param_models/test_tutorial002.py:175-233  test_openapi_schema  [function]
  10  0.5417  tests/test_tutorial/test_path_params_numeric_validations/test_tutorial005.py:148-207  test_openapi_schema  [function]
```

### g09: expected file at rank 1

When I write @app.get("/items") above a function, what chain of calls registers the route and builds the structure describing the function's parameters?

Expected: `fastapi/applications.py`, `fastapi/routing.py`, `fastapi/dependencies/utils.py`

```
*  1  0.5876  fastapi/routing.py:2950-2967  APIRouter.route  [method]
   2  0.5817  fastapi/openapi/utils.py:377-418  get_openapi_path  [function]
*  3  0.5794  fastapi/routing.py:1455-1515  _EffectiveRouteContext.from_api_route  [method]
   4  0.5737  fastapi/openapi/utils.py:311-376  get_openapi_path  [function]
*  5  0.5736  fastapi/routing.py:994-1071  _populate_api_route_state  [function]
   6  0.5716  tests/test_operations_signatures.py:1-5  <module>  [module]
*  7  0.5701  fastapi/routing.py:1258-1282  APIRoute.get_route_handler  [method]
*  8  0.5700  fastapi/routing.py:6134-6226  APIRouter.trace  [method]
*  9  0.5665  fastapi/routing.py:888-902  _build_dependant_with_parameterless_dependencies  [function]
  10  0.5628  tests/memory_benchmarks/test_dependency_graph.py:21-72  _create_app  [function]
```

### g10: expected file at rank 1

Which dependencies does the endpoint that opts out of caching declare, and does the shared counter dependency run once or twice per request there?

Expected: `tests/test_dependency_cache.py`

```
*  1  0.6503  tests/test_dependency_cache.py:74-81  test_sub_counter_no_cache  [function]
*  2  0.6467  tests/test_dependency_cache.py:30-35  get_sub_counter_no_cache  [function]
*  3  0.6207  tests/test_dependency_cache.py:64-71  test_sub_counter  [function]
*  4  0.6176  tests/test_dependency_cache.py:84-91  test_security_cache  [function]
*  5  0.6128  tests/test_dependency_cache.py:54-61  test_normal_counter  [function]
*  6  0.5990  tests/test_dependency_cache.py:1-6  <module>  [module]
*  7  0.5863  tests/test_dependency_cache.py:23-27  get_sub_counter  [function]
*  8  0.5836  tests/test_dependency_cache.py:18-20  get_counter  [function]
*  9  0.5806  tests/test_dependency_cache.py:38-48  get_scope_counter  [function]
* 10  0.5732  tests/test_dependency_cache.py:9-11  dep_counter  [function]
```

### g11: expected file at rank 1

What changes for an endpoint that lists Security(process_auth) in its decorator's dependencies when the scopes are omitted, compared with giving it scopes a and b?

Expected: `tests/test_dependency_paramless.py`

```
*  1  0.7557  tests/test_dependency_paramless.py:35-40  get_parameterless_with_scopes  [function]
*  2  0.7343  tests/test_dependency_paramless.py:15-25  process_auth  [function]
*  3  0.7057  tests/test_dependency_paramless.py:43-48  get_parameterless_without_scopes  [function]
   4  0.6830  tests/test_security_scopes_dont_propagate.py:28-32  get_scopes  [function]
*  5  0.6790  tests/test_dependency_paramless.py:28-32  get_credentials  [function]
   6  0.6752  tests/test_security_scopes_dont_propagate.py:38-44  test_security_scopes_dont_propagate  [function]
   7  0.6668  tests/test_security_scopes_sub_dependency.py:1-9  <module>  [module]
   8  0.6647  tests/test_security_scopes_dont_propagate.py:18-22  dep3  [function]
   9  0.6596  tests/test_security_scopes.py:1-5  <module>  [module]
  10  0.6584  tests/test_dependency_cache.py:38-48  get_scope_counter  [function]
```

### g12: expected file at rank 9

If an APIRouter is created with dependencies, included into an app with more dependencies, and the endpoint also declares its own, how are they combined and in what order do they run relative to the endpoint's parameter dependencies?

Expected: `fastapi/routing.py`

```
   1  0.7021  tests/test_router_include_context.py:549-603  test_effective_body_fields_from_app_router_include_and_route_match_openapi  [function]
   2  0.6747  tests/test_frontend.py:374-398  test_include_router_frontend_dependencies_apply_in_nested_order  [function]
   3  0.6701  tests/test_router_include_context.py:138-215  test_router_include_context_matches_flattened_include_metadata  [function]
   4  0.6541  tests/test_ws_dependencies.py:48-51  <module>  [module]
   5  0.6541  tests/test_router_include_context.py:218-246  test_live_route_addition_uses_include_metadata_for_runtime_and_openapi  [function]
   6  0.6540  tests/test_include_router_defaults_overrides.py:106-141  <module>  [module]
   7  0.6459  tests/test_include_router_defaults_overrides.py:253-344  <module>  [module]
   8  0.6357  tests/test_include_router_defaults_overrides.py:1-7  <module>  [module]
*  9  0.6300  fastapi/routing.py:1334-1370  _RouterIncludeContext.for_include  [method]
* 10  0.6291  fastapi/routing.py:1517-1540  _EffectiveRouteContext.from_frontend_route_group  [method]
```

### g13: expected file at rank 1

Two sub-modules each define a compute endpoint taking two body fields; how are they mounted into one application, and which request paths do the tests send?

Expected: `tests/test_modules_same_name_body/app/a.py`, `tests/test_modules_same_name_body/app/b.py`, `tests/test_modules_same_name_body/app/main.py`, `tests/test_modules_same_name_body/test_main.py`

```
*  1  0.5957  tests/test_modules_same_name_body/test_main.py:10-17  test_post  [function]
*  2  0.5951  tests/test_modules_same_name_body/app/b.py:6-8  compute  [function]
*  3  0.5894  tests/test_modules_same_name_body/app/a.py:6-8  compute  [function]
*  4  0.5620  tests/test_modules_same_name_body/test_main.py:20-26  test_post_invalid  [function]
*  5  0.5324  tests/test_modules_same_name_body/test_main.py:29-91  test_openapi_schema  [function]
*  6  0.5306  tests/test_modules_same_name_body/test_main.py:92-156  test_openapi_schema  [function]
*  7  0.5060  tests/test_modules_same_name_body/app/main.py:1-8  <module>  [module]
   8  0.4927  tests/test_computed_fields.py:1-4  <module>  [module]
   9  0.4915  tests/test_openapi_separate_input_output_schemas.py:143-156  test_with_computed_field  [function]
  10  0.4768  tests/test_multi_body_errors.py:1-9  <module>  [module]
```

### g14: NOT found in top 10

When a test sets app.dependency_overrides[original] = replacement, how does the replacement end up being called at request time?

Expected: `fastapi/applications.py`, `fastapi/routing.py`, `fastapi/dependencies/utils.py`

```
   1  0.7390  tests/test_dependency_overrides.py:1-7  <module>  [module]
   2  0.7130  tests/test_dependency_overrides.py:296-301  test_override_with_sub_decorator_depends_k_bar  [function]
   3  0.7126  tests/test_route_handler_wrapping.py:108-134  test_cached_handler_uses_live_dependency_overrides_and_route_additions  [function]
   4  0.7086  tests/test_dependency_overrides.py:171-213  test_override_simple  [function]
   5  0.7079  tests/test_dependency_security_overrides.py:44-52  test_override_data  [function]
   6  0.7061  tests/test_dependency_overrides.py:252-257  test_override_with_sub_main_depends_k_bar  [function]
   7  0.7047  tests/test_dependency_overrides.py:340-345  test_override_with_sub_router_depends_k_bar  [function]
   8  0.7045  tests/test_dependency_overrides.py:278-293  test_override_with_sub_decorator_depends_q_foo  [function]
   9  0.7044  tests/test_dependency_overrides.py:384-389  test_override_with_sub_router_decorator_depends_k_bar  [function]
  10  0.7043  tests/test_dependency_security_overrides.py:55-63  test_override_security  [function]
```

### g15: expected file at rank 1

How is /openapi.json served so that a per-request root_path shows up in servers without being stored in the cached schema, and which tests check this?

Expected: `fastapi/applications.py`, `tests/test_openapi_cache_root_path.py`

```
*  1  0.6778  tests/test_openapi_cache_root_path.py:5-23  test_root_path_does_not_persist_across_requests  [function]
*  2  0.6721  tests/test_openapi_cache_root_path.py:48-59  test_legitimate_root_path_still_appears  [function]
   3  0.6677  tests/test_tutorial/test_behind_a_proxy/test_tutorial003.py:15-48  test_openapi_schema  [function]
   4  0.6639  tests/test_tutorial/test_behind_a_proxy/test_tutorial004.py:15-47  test_openapi_schema  [function]
   5  0.6596  tests/test_openapi_servers.py:30-60  test_openapi_schema  [function]
   6  0.6396  tests/test_tutorial/test_extending_openapi/test_tutorial001.py:15-50  test_openapi_schema  [function]
   7  0.6391  tests/test_tutorial/test_behind_a_proxy/test_tutorial002.py:15-38  test_openapi  [function]
   8  0.6382  tests/test_tutorial/test_behind_a_proxy/test_tutorial001.py:15-38  test_openapi  [function]
   9  0.6352  tests/test_tutorial/test_debugging/test_tutorial001.py:43-65  test_openapi_schema  [function]
* 10  0.6348  tests/test_openapi_cache_root_path.py:26-45  test_multiple_different_root_paths_do_not_accumulate  [function]
```

`*` marks a chunk of an expected file.
