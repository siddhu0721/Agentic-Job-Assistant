import assert from "node:assert/strict";
import { test } from "node:test";
import { passwordLengthError } from "../src/lib/auth-validation.ts";
import { responseError } from "../src/lib/http.ts";

test("registration requires 15 characters while login accepts legacy passwords", () => {
  assert.match(passwordLengthError("123456789012", true), /15 to 128/);
  assert.equal(passwordLengthError("123456789012", false), undefined);
  assert.equal(passwordLengthError("🙂".repeat(128), true), undefined);
  assert.match(passwordLengthError("🙂".repeat(129), false), /128/);
});

test("throttle message uses Retry-After and handles a missing header", async () => {
  const throttled = new Response('{"detail":"Too many requests."}', {
    status: 429, headers: {"Retry-After": "61"},
  });
  const error = await responseError(throttled, "Sign-in failed.");
  assert.equal(error.status, 429);
  assert.equal(error.retryAfterSeconds, 61);
  assert.match(error.message, /2 min/);
  const fallback = await responseError(new Response(null, {status: 429}), "Sign-in failed.");
  assert.match(fallback.message, /wait before trying again/);
  assert.equal(fallback.retryAfterSeconds, undefined);
});
