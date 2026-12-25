# Identifier queries through the hybrid search (S12)

The same five queries as `identifier-queries.md` (S09), run as `rag search "<query>" --debug --limit 5` with the chosen fusion settings (k=10, sparse weight 0.75, test weight 0.8). Each cell is the rank the channel gave the chunk and, in brackets, its score. A blank cell means the channel did not return it within the depth of 50.

## OAuth2PasswordBearer

```text
        fused  dense           sparse          result
  1   0.15341  1 (0.8217)      2 (27.03)       fastapi/security/oauth2.py:433-440  OAuth2PasswordBearer  [class_header]
  2   0.11608  3 (0.7729)      1 (27.62)       tests/test_security_oauth2_password_bearer_optional_description.py:1-12  <module>  [module]
  3   0.10667  2 (0.7779)      5 (26.09)       tests/test_security_oauth2_password_bearer_optional.py:1-8  <module>  [module]
  4   0.09615  6 (0.7587)      3 (26.77)       tests/test_dependency_paramless.py:1-12  <module>  [module]
  5   0.09454  7 (0.7583)      11 (18.28)      fastapi/security/oauth2.py:442-534  OAuth2PasswordBearer.__init__  [method]
```

## solve_dependencies

```text
        fused  dense           sparse          result
  1   0.14583  2 (0.5386)      2 (13.55)       fastapi/dependencies/utils.py:586-618  solve_dependencies  [function]
  2   0.14091  1 (0.5647)      5 (12.29)       fastapi/dependencies/utils.py:619-680  solve_dependencies  [function]
  3   0.13961  4 (0.5163)      1 (15.50)       fastapi/routing.py:2259-2299  _FrontendRouteGroup._solve_dependencies  [method]
  4   0.11859  3 (0.5180)      8 (8.11)        fastapi/dependencies/utils.py:681-731  solve_dependencies  [function]
  5   0.09449  11 (0.4626)     6 (11.25)       fastapi/dependencies/utils.py:566-574  _solve_generator  [function]
```

## dependency_overrides

```text
        fused  dense           sparse          result
  1   0.12273  1 (0.6742)      2 (18.12)       tests/test_dependency_security_overrides.py:55-63  test_override_security  [function]
  2   0.12121  2 (0.6737)      1 (18.12)       tests/test_dependency_security_overrides.py:44-52  test_override_data  [function]
  3   0.09464  4 (0.6631)      6 (17.38)       tests/test_dependency_overrides.py:216-231  test_override_with_sub_main_depends  [function]
  4   0.09154  3 (0.6662)      10 (17.22)      tests/test_dependency_overrides.py:234-249  test_override_with_sub__main_depends_q_foo  [function]
  5   0.09060  8 (0.6558)      3 (17.59)       tests/test_dependency_overrides.py:296-301  test_override_with_sub_decorator_depends_k_bar  [function]
```

## RequestValidationError

```text
        fused  dense           sparse          result
  1   0.15341  1 (0.7158)      2 (18.73)       fastapi/exceptions.py:212-212  RequestValidationError  [class_header]
  2   0.11859  3 (0.6675)      8 (16.24)       fastapi/exceptions.py:213-221  RequestValidationError.__init__  [method]
  3   0.10455  6 (0.6404)      1 (19.62)       tests/test_validation_error_context.py:32-36  request_validation_handler  [function]
  4   0.09321  7 (0.6398)      3 (16.92)       tests/test_validation_error_context.py:162-168  test_validation_error_with_no_context  [function]
  5   0.08872  4 (0.6546)      9 (15.80)       tests/test_validation_error_context.py:1-8  <module>  [module]
```

## jsonable_encoder

```text
        fused  dense           sparse          result
  1   0.10920  1 (0.7649)      31 (16.16)      fastapi/encoders.py:219-280  jsonable_encoder  [function]
  2   0.10256  2 (0.7578)      29 (17.80)      fastapi/encoders.py:281-366  jsonable_encoder  [function]
  3   0.09714  4 (0.7329)      5 (25.66)       tests/test_jsonable_encoder.py:112-122  test_encode_dictable  [function]
  4   0.09665  9 (0.7183)      1 (26.03)       tests/test_jsonable_encoder.py:125-131  test_encode_dataclass  [function]
  5   0.08992  7 (0.7222)      4 (25.81)       tests/test_jsonable_encoder.py:99-109  test_encode_class  [function]
```

For `jsonable_encoder` the sparse channel puts the two definitions in `fastapi/encoders.py` at ranks 31 and 29 (test files named after the identifier win it), while dense has them at 1 and 2; the fused list opens with the definitions. In S09 the sparse top 5 was all tests. For `OAuth2PasswordBearer` and `RequestValidationError` the definition stays first. `dependency_overrides` is a name that only tests use, so tests are the answer there.
