# Sparse retrieval baseline, beside the dense one

The 15 golden questions asked of the sparse index alone: the words of the question against the words of the chunks (BM25 over code tokens), no dense search, no fusion, no rerank, no query rewriting. A question is *found* when a chunk of an expected file is among the top 10.

The dense column is the baseline of sprint 08 (`reports/dense-baseline.md`), read from that report: the questions were not asked of the dense index again, because sprint 09 sends nothing to the embedding service.

- Repository: `fastapi@f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007`
- Collection `chunks_hybrid`: 5604 points; the sparse weights use an average document length of 83.2 tokens

## Summary

| Measure | Dense (S08) | Sparse |
|---|---|---|
| Expected file in top 1 | 11/15 (73%) | 6/15 (40%) |
| Expected file in top 3 | 11/15 (73%) | 7/15 (47%) |
| Expected file in top 5 | 11/15 (73%) | 8/15 (53%) |
| Expected file in top 10 | 13/15 (87%) | 10/15 (67%) |
| Mean reciprocal rank of the first expected file | 0.752 | 0.471 |
| Expected symbol or lines in top 10 | 12/15 (80%) | 7/15 (47%) |
| Every expected file in top 10 | 9/15 (60%) | 5/15 (33%) |
| Expected file in top 10 of at least one of the two | 14/15 (93%) |  |

The last row is not a fusion: it counts the questions that one channel or the other finds, which is the most a fusion of the two could hope to find.

### By question type

| Type | Questions | Dense: file in top 10 | Sparse: file in top 10 |
|---|---:|---:|---:|
| definition | 3 | 3 | 1 |
| dependencies | 3 | 3 | 2 |
| flow | 3 | 2 | 3 |
| how_it_works | 3 | 3 | 2 |
| multi_file | 3 | 2 | 2 |

## Questions

`File rank` is the rank of the first chunk of an expected file, `Files` the expected files found in the top 10 out of those expected, `Place rank` the rank of the first chunk that overlaps an expected line range (or is an expected symbol). D is dense, S is sparse.

| Id | Type | File rank D | File rank S | Files D | Files S | Place rank D | Place rank S | Question |
|---|---|---:|---:|---:|---:|---:|---:|---|
| g01 | definition | 1 | - | 1/1 | 0/1 | 1 | - | Where is the container class defined that records everyth... |
| g02 | definition | 1 | - | 1/1 | 0/1 | 1 | - | Which helper decides whether a response with a given stat... |
| g03 | definition | 6 | 2 | 1/1 | 1/1 | 6 | 2 | Where is SecurityScopes defined and what attributes does ... |
| g04 | how_it_works | 1 | 1 | 1/2 | 1/2 | 1 | 8 | How does OAuth2PasswordBearer pull the token out of a req... |
| g05 | how_it_works | 1 | - | 1/1 | 0/1 | 1 | - | How does FastAPI decide, for each parameter of a path ope... |
| g06 | how_it_works | 1 | 6 | 1/1 | 1/1 | 2 | 6 | For a dependency that uses yield, what does the scope arg... |
| g07 | flow | 1 | 4 | 1/2 | 1/2 | 1 | 5 | Walk through what happens inside a path operation from th... |
| g08 | flow | - | 1 | 0/4 | 2/4 | - | - | What is the path from a request failing parameter validat... |
| g09 | flow | 1 | 7 | 1/3 | 1/3 | - | - | When I write @app.get("/items") above a function, what ch... |
| g10 | dependencies | 1 | - | 1/1 | 0/1 | 1 | - | Which dependencies does the endpoint that opts out of cac... |
| g11 | dependencies | 1 | 1 | 1/1 | 1/1 | 1 | 1 | What changes for an endpoint that lists Security(process_... |
| g12 | dependencies | 9 | 1 | 1/1 | 1/1 | 9 | - | If an APIRouter is created with dependencies, included in... |
| g13 | multi_file | 1 | 1 | 4/4 | 3/4 | 1 | 9 | Two sub-modules each define a compute endpoint taking two... |
| g14 | multi_file | - | - | 0/3 | 0/3 | - | - | When a test sets app.dependency_overrides[original] = rep... |
| g15 | multi_file | 1 | 1 | 1/2 | 2/2 | 1 | 3 | How is /openapi.json served so that a per-request root_pa... |

### Where the two differ

- Found by dense only: g01, g02, g05, g10
- Found by sparse only: g08
- Found by neither: g14

## Hits per question

### g01: NOT found in top 10

Where is the container class defined that records everything FastAPI learns about an endpoint's inputs (path, query, header, cookie and body fields, plus its sub-dependencies and scopes)?

Expected: `fastapi/dependencies/models.py`

```
   1  36.7917  fastapi/security/oauth2.py:653-664  SecurityScopes  [class_header]
   2  34.3715  fastapi/param_functions.py:2372-2460  Security  [function]
   3  32.6135  fastapi/applications.py:3585-3669  FastAPI.head  [method]
   4  32.6135  fastapi/applications.py:2839-2923  FastAPI.delete  [method]
   5  32.6135  fastapi/applications.py:1710-1794  FastAPI.get  [method]
   6  32.6135  fastapi/applications.py:4336-4420  FastAPI.trace  [method]
   7  32.6135  fastapi/applications.py:3212-3296  FastAPI.options  [method]
   8  32.4190  fastapi/security/oauth2.py:14-57  OAuth2PasswordRequestForm  [class_header]
   9  31.1688  fastapi/applications.py:301-391  FastAPI.__init__  [method]
  10  30.6539  fastapi/security/oauth2.py:442-534  OAuth2PasswordBearer.__init__  [method]
```

### g02: NOT found in top 10

Which helper decides whether a response with a given status code is allowed to carry a body, and which codes does it rule out?

Expected: `fastapi/utils.py`

```
   1  21.7550  fastapi/applications.py:799-881  FastAPI.__init__  [method]
   2  20.1226  fastapi/applications.py:3958-4017  FastAPI.patch  [method]
   3  20.1226  fastapi/applications.py:2461-2520  FastAPI.post  [method]
   4  20.0970  fastapi/routing.py:4543-4602  APIRouter.delete  [method]
   5  20.0970  fastapi/routing.py:4920-4979  APIRouter.options  [method]
   6  20.0970  fastapi/routing.py:3402-3461  APIRouter.get  [method]
   7  19.5217  fastapi/applications.py:2083-2155  FastAPI.put  [method]
   8  19.5005  fastapi/routing.py:6061-6133  APIRouter.trace  [method]
   9  19.5005  fastapi/routing.py:5297-5369  APIRouter.head  [method]
  10  19.5005  fastapi/routing.py:3779-3851  APIRouter.put  [method]
```

### g03: expected file at rank 2

Where is SecurityScopes defined and what attributes does an instance expose?

Expected: `fastapi/security/oauth2.py`

```
   1  26.4421  tests/test_dependency_paramless.py:15-25  process_auth  [function]
*  2  23.8070  fastapi/security/oauth2.py:666-693  SecurityScopes.__init__  [method]
*  3  22.7444  fastapi/security/oauth2.py:653-664  SecurityScopes  [class_header]
   4  22.1271  tests/test_security_scopes_dont_propagate.py:10-11  security1  [function]
   5  22.1271  tests/test_security_scopes_dont_propagate.py:14-15  security2  [function]
   6  21.5364  tests/test_dependency_security_overrides.py:8-9  get_user  [function]
   7  21.4105  tests/test_dependency_security_overrides.py:12-13  get_user_override  [function]
   8  17.7663  tests/test_security_scopes_dont_propagate.py:1-7  <module>  [module]
   9  17.4597  tests/test_security_scopes_sub_dependency.py:1-9  <module>  [module]
  10  16.6858  tests/test_dependency_security_overrides.py:1-5  <module>  [module]
```

### g04: expected file at rank 1

How does OAuth2PasswordBearer pull the token out of a request, and what does it do when the Authorization header is missing or is not a bearer one?

Expected: `fastapi/security/oauth2.py`, `fastapi/security/utils.py`

```
*  1  54.5685  fastapi/security/oauth2.py:442-534  OAuth2PasswordBearer.__init__  [method]
*  2  47.6432  fastapi/security/oauth2.py:553-640  OAuth2AuthorizationCodeBearer.__init__  [method]
*  3  45.8510  fastapi/security/oauth2.py:433-440  OAuth2PasswordBearer  [class_header]
   4  43.0667  fastapi/security/http.py:254-301  HTTPBearer.__init__  [method]
*  5  41.5073  fastapi/security/oauth2.py:14-57  OAuth2PasswordRequestForm  [class_header]
*  6  40.2427  fastapi/security/oauth2.py:343-399  OAuth2.__init__  [method]
*  7  39.7053  fastapi/security/oauth2.py:162-224  OAuth2PasswordRequestFormStrict  [class_header]
*  8  39.6829  fastapi/security/oauth2.py:536-544  OAuth2PasswordBearer.__call__  [method]
   9  37.4705  fastapi/security/api_key.py:179-228  APIKeyHeader.__init__  [method]
  10  34.6067  fastapi/security/http.py:140-195  HTTPBasic.__init__  [method]
```

### g05: NOT found in top 10

How does FastAPI decide, for each parameter of a path operation function, whether it is a path parameter, a query parameter, a body field or a dependency?

Expected: `fastapi/dependencies/utils.py`

```
   1  34.0189  fastapi/param_functions.py:1323-1421  Body  [function]
   2  32.6564  fastapi/param_functions.py:357-468  Query  [function]
   3  31.4136  fastapi/param_functions.py:13-118  Path  [function]
   4  29.6159  fastapi/param_functions.py:701-805  Header  [function]
   5  29.5808  fastapi/param_functions.py:1968-2070  File  [function]
   6  29.5409  fastapi/param_functions.py:1653-1755  Form  [function]
   7  27.3927  fastapi/param_functions.py:1018-1119  Cookie  [function]
   8  26.7620  fastapi/applications.py:2156-2248  FastAPI.put  [method]
   9  26.4869  fastapi/applications.py:715-798  FastAPI.__init__  [method]
  10  26.4143  fastapi/routing.py:4234-4326  APIRouter.post  [method]
```

### g06: expected file at rank 6

For a dependency that uses yield, what does the scope argument of Depends change about when its cleanup runs if the endpoint returns a StreamingResponse?

Expected: `tests/test_dependency_yield_scope.py`

```
   1  35.3705  tests/test_telemetry/test_http.py:302-328  test_stream_completes_before_background_and_cleanup  [function]
   2  34.8793  fastapi/param_functions.py:2283-2369  Depends  [function]
   3  32.3888  tests/test_telemetry/test_exceptions.py:112-144  test_errors_after_response_started_are_logged  [function]
   4  30.5950  fastapi/sse.py:20-33  EventSourceResponse  [class]
   5  30.2511  tests/test_response_dependency.py:97-121  test_response_dependency_returns_different_response_instance  [function]
*  6  29.1804  tests/test_dependency_yield_scope.py:79-84  function_scope  [function]
*  7  29.1804  tests/test_dependency_yield_scope.py:87-92  request_scope  [function]
*  8  28.0778  tests/test_dependency_yield_scope.py:127-134  get_regular_function_scope  [function]
*  9  27.9819  tests/test_dependency_yield_scope.py:117-124  get_named_function_scope  [function]
  10  27.3688  tests/test_stream_status_code.py:89-97  raw_dependency  [function]
```

### g07: expected file at rank 4

Walk through what happens inside a path operation from the moment a JSON POST body arrives until the Response object is built from the endpoint's return value.

Expected: `fastapi/routing.py`, `fastapi/dependencies/utils.py`

```
   1  22.2543  fastapi/openapi/docs.py:9-19  _html_safe_json  [function]
   2  19.6332  fastapi/param_functions.py:1323-1421  Body  [function]
   3  19.3165  tests/test_tutorial/test_response_cookies/test_tutorial002.py:8-12  test_path_operation  [function]
*  4  18.5839  fastapi/routing.py:4161-4233  APIRouter.post  [method]
*  5  18.0493  fastapi/routing.py:726-784  get_request_handler  [function]
   6  17.8618  fastapi/applications.py:2461-2520  FastAPI.post  [method]
   7  17.7918  tests/test_union_body_discriminator.py:80-138  test_discriminator_pydantic_v2  [function]
   8  17.4197  fastapi/applications.py:4336-4420  FastAPI.trace  [method]
   9  17.4197  fastapi/applications.py:3212-3296  FastAPI.options  [method]
  10  17.4197  fastapi/applications.py:2839-2923  FastAPI.delete  [method]
```

### g08: expected file at rank 1

What is the path from a request failing parameter validation to the client receiving a 422 JSON error, and where is the handler for that error registered?

Expected: `fastapi/routing.py`, `fastapi/exceptions.py`, `fastapi/exception_handlers.py`, `fastapi/applications.py`

```
*  1  27.1045  fastapi/applications.py:2461-2520  FastAPI.post  [method]
*  2  27.1045  fastapi/applications.py:3958-4017  FastAPI.patch  [method]
*  3  27.0747  fastapi/routing.py:3402-3461  APIRouter.get  [method]
*  4  27.0747  fastapi/routing.py:4543-4602  APIRouter.delete  [method]
*  5  27.0747  fastapi/routing.py:4920-4979  APIRouter.options  [method]
*  6  26.6389  fastapi/applications.py:2083-2155  FastAPI.put  [method]
*  7  26.6138  fastapi/routing.py:5679-5751  APIRouter.patch  [method]
*  8  26.6138  fastapi/routing.py:3779-3851  APIRouter.put  [method]
*  9  26.6138  fastapi/routing.py:5297-5369  APIRouter.head  [method]
* 10  26.6138  fastapi/routing.py:6061-6133  APIRouter.trace  [method]
```

### g09: expected file at rank 7

When I write @app.get("/items") above a function, what chain of calls registers the route and builds the structure describing the function's parameters?

Expected: `fastapi/applications.py`, `fastapi/routing.py`, `fastapi/dependencies/utils.py`

```
   1  21.4796  tests/test_frontend.py:423-445  test_frontend_dependencies_do_not_run_when_api_route_wins  [function]
   2  21.3130  tests/test_tutorial/test_stream_data/test_tutorial001.py:21-34  <module>  [module]
   3  18.5041  tests/test_router_include_context.py:386-415  test_original_api_route_get_route_handler_is_called_after_inclusion  [function]
   4  18.2589  tests/test_router_include_context.py:418-445  test_original_api_route_matches_is_called_after_inclusion  [function]
   5  17.6540  tests/test_router_include_context.py:360-383  test_original_api_route_subclass_instance_is_called_after_inclusion  [function]
   6  17.5417  fastapi/security/oauth2.py:653-664  SecurityScopes  [class_header]
*  7  16.7434  fastapi/routing.py:2422-2527  APIRouter.__init__  [method]
   8  16.2097  tests/test_router_include_context.py:218-246  test_live_route_addition_uses_include_metadata_for_runtime_and_openapi  [function]
   9  16.0286  fastapi/param_functions.py:2283-2369  Depends  [function]
  10  15.7476  fastapi/telemetry/_api.py:88-114  TelemetryData  [class]
```

### g10: NOT found in top 10

Which dependencies does the endpoint that opts out of caching declare, and does the shared counter dependency run once or twice per request there?

Expected: `tests/test_dependency_cache.py`

```
   1  25.9701  tests/test_dependency_contextvars.py:41-52  test_dependency_contextvars  [function]
   2  25.2279  fastapi/param_functions.py:2372-2460  Security  [function]
   3  25.0299  fastapi/param_functions.py:2283-2369  Depends  [function]
   4  23.4408  fastapi/routing.py:126-167  request_response  [function]
   5  20.6221  fastapi/security/oauth2.py:162-224  OAuth2PasswordRequestFormStrict  [class_header]
   6  20.1713  tests/test_security_scopes.py:39-45  test_security_scopes_dependency_called_once  [function]
   7  20.1553  fastapi/telemetry/_runtime.py:85-148  _configure_from_environment  [function]
   8  19.3218  tests/test_route_handler_wrapping.py:9-54  test_endpoint_wrapper_does_not_accumulate_across_requests  [function]
   9  19.1931  fastapi/security/oauth2.py:14-57  OAuth2PasswordRequestForm  [class_header]
  10  18.9207  fastapi/security/oauth2.py:442-534  OAuth2PasswordBearer.__init__  [method]
```

### g11: expected file at rank 1

What changes for an endpoint that lists Security(process_auth) in its decorator's dependencies when the scopes are omitted, compared with giving it scopes a and b?

Expected: `tests/test_dependency_paramless.py`

```
*  1  59.8049  tests/test_dependency_paramless.py:15-25  process_auth  [function]
*  2  42.1498  tests/test_dependency_paramless.py:35-40  get_parameterless_with_scopes  [function]
   3  39.0070  fastapi/security/oauth2.py:653-664  SecurityScopes  [class_header]
*  4  38.4185  tests/test_dependency_paramless.py:43-48  get_parameterless_without_scopes  [function]
   5  37.9379  fastapi/param_functions.py:2372-2460  Security  [function]
   6  34.8615  fastapi/security/oauth2.py:14-57  OAuth2PasswordRequestForm  [class_header]
   7  34.3884  fastapi/security/oauth2.py:162-224  OAuth2PasswordRequestFormStrict  [class_header]
   8  34.3730  fastapi/security/oauth2.py:442-534  OAuth2PasswordBearer.__init__  [method]
*  9  32.5656  tests/test_dependency_paramless.py:28-32  get_credentials  [function]
  10  31.6675  fastapi/applications.py:2249-2319  FastAPI.put  [method]
```

### g12: expected file at rank 1

If an APIRouter is created with dependencies, included into an app with more dependencies, and the endpoint also declares its own, how are they combined and in what order do they run relative to the endpoint's parameter dependencies?

Expected: `fastapi/routing.py`

```
*  1  45.7380  fastapi/routing.py:351-364  run_endpoint_function  [function]
*  2  41.9783  fastapi/routing.py:4689-4762  APIRouter.delete  [method]
*  3  41.9783  fastapi/routing.py:5066-5139  APIRouter.options  [method]
*  4  41.9783  fastapi/routing.py:3548-3621  APIRouter.get  [method]
*  5  41.5131  fastapi/routing.py:3945-4015  APIRouter.put  [method]
*  6  41.5131  fastapi/routing.py:5845-5915  APIRouter.patch  [method]
*  7  41.5131  fastapi/routing.py:5463-5533  APIRouter.head  [method]
*  8  41.5131  fastapi/routing.py:4327-4397  APIRouter.post  [method]
*  9  41.5131  fastapi/routing.py:6227-6297  APIRouter.trace  [method]
  10  38.4735  fastapi/applications.py:301-391  FastAPI.__init__  [method]
```

### g13: expected file at rank 1

Two sub-modules each define a compute endpoint taking two body fields; how are they mounted into one application, and which request paths do the tests send?

Expected: `tests/test_modules_same_name_body/app/a.py`, `tests/test_modules_same_name_body/app/b.py`, `tests/test_modules_same_name_body/app/main.py`, `tests/test_modules_same_name_body/test_main.py`

```
*  1  27.6152  tests/test_modules_same_name_body/test_main.py:29-91  test_openapi_schema  [function]
   2  27.2611  fastapi/applications.py:3775-3851  FastAPI.head  [method]
   3  27.2611  fastapi/applications.py:1900-1976  FastAPI.get  [method]
   4  27.2611  fastapi/applications.py:4526-4602  FastAPI.trace  [method]
   5  27.2611  fastapi/applications.py:3402-3478  FastAPI.options  [method]
   6  27.2611  fastapi/applications.py:3029-3105  FastAPI.delete  [method]
   7  25.9714  fastapi/security/oauth2.py:162-224  OAuth2PasswordRequestFormStrict  [class_header]
   8  24.9973  fastapi/applications.py:799-881  FastAPI.__init__  [method]
*  9  24.7198  tests/test_modules_same_name_body/app/b.py:6-8  compute  [function]
* 10  24.7198  tests/test_modules_same_name_body/app/a.py:6-8  compute  [function]
```

### g14: NOT found in top 10

When a test sets app.dependency_overrides[original] = replacement, how does the replacement end up being called at request time?

Expected: `fastapi/applications.py`, `fastapi/routing.py`, `fastapi/dependencies/utils.py`

```
   1  24.5078  fastapi/param_functions.py:2283-2369  Depends  [function]
   2  22.9145  tests/test_route_handler_wrapping.py:108-134  test_cached_handler_uses_live_dependency_overrides_and_route_additions  [function]
   3  19.8238  tests/test_dependency_security_overrides.py:44-52  test_override_data  [function]
   4  19.8238  tests/test_dependency_security_overrides.py:55-63  test_override_security  [function]
   5  19.3568  tests/test_tutorial/test_extra_data_types/test_tutorial001.py:105-163  test_openapi_schema  [function]
   6  19.2201  tests/test_dependency_overrides.py:296-301  test_override_with_sub_decorator_depends_k_bar  [function]
   7  19.1011  tests/test_dependency_overrides.py:252-257  test_override_with_sub_main_depends_k_bar  [function]
   8  19.1011  tests/test_dependency_overrides.py:340-345  test_override_with_sub_router_depends_k_bar  [function]
   9  18.9836  tests/test_dependency_overrides.py:304-319  test_override_with_sub_router_depends  [function]
  10  18.9836  tests/test_dependency_overrides.py:216-231  test_override_with_sub_main_depends  [function]
```

### g15: expected file at rank 1

How is /openapi.json served so that a per-request root_path shows up in servers without being stored in the cached schema, and which tests check this?

Expected: `fastapi/applications.py`, `tests/test_openapi_cache_root_path.py`

```
*  1  38.0712  fastapi/applications.py:882-967  FastAPI.__init__  [method]
*  2  36.8069  fastapi/applications.py:610-714  FastAPI.__init__  [method]
*  3  35.3280  fastapi/applications.py:1142-1195  FastAPI.setup  [method]
*  4  33.3402  fastapi/applications.py:301-391  FastAPI.__init__  [method]
*  5  32.6210  tests/test_openapi_cache_root_path.py:5-23  test_root_path_does_not_persist_across_requests  [function]
*  6  32.3404  tests/test_openapi_cache_root_path.py:62-75  test_configured_servers_not_mutated  [function]
*  7  32.1163  tests/test_openapi_cache_root_path.py:26-45  test_multiple_different_root_paths_do_not_accumulate  [function]
*  8  31.4628  fastapi/applications.py:799-881  FastAPI.__init__  [method]
*  9  29.1200  fastapi/applications.py:1286-1363  FastAPI.frontend  [method]
* 10  29.0622  tests/test_openapi_cache_root_path.py:48-59  test_legitimate_root_path_still_appears  [function]
```

`*` marks a chunk of an expected file.
