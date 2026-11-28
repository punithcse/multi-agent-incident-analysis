# Security

## Repeated login failures
Symptoms: login failed or authentication failed for a user or from a source address.
1. Count failures by account and by source address over the last hour.
2. Check whether any attempt from the same source later succeeded.
3. Ask the account owner whether the attempts were expected.
4. If it looks like an attack, ask the security owner to decide on blocking or a password reset.

## Secret written to a log
Symptoms: a log message includes a password, token or API key value, even if it is shown as redacted.
1. Find which code or service writes the secret to the log, without copying the value.
2. Check who can read the logs and where they are copied.
3. Ask the secret's owner to plan changing the exposed credential.
4. Fix the logging code so that the value is masked before it is written.
