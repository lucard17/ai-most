# Tasks

- [x] 1. `inbox.role_name`: a title as a role name, None when it cannot name an inbox
- [x] 2. `hooks.role_of` through `role_name`; the cache keeps the raw title
- [x] 3. GitLab hook through `role_name`
- [x] 4. Regression: a free title passes every hook, does not resurrect the cached role; the GitLab hook links nothing
