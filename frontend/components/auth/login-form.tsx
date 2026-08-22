"use client";

import { AlertTriangle, LoaderCircle } from "lucide-react";
import { useState } from "react";

import { describeError } from "@/components/common/error-state";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useLogin } from "@/lib/api/hooks";

/**
 * Sign-in form (use case UC-01).
 *
 * Submits credentials to the backend, which replies with httpOnly cookies. No
 * token is ever handled by this component.
 */
export function LoginForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const login = useLogin();

  return (
    <form
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        login.mutate({ email: email.trim(), password });
      }}
      className="space-y-4"
    >
      <div className="space-y-1.5">
        <label htmlFor="email" className="block text-table font-medium">
          Email
        </label>
        <Input
          id="email"
          type="email"
          name="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          autoComplete="username"
          autoFocus
          required
          disabled={login.isPending}
          aria-invalid={login.isError || undefined}
        />
      </div>

      <div className="space-y-1.5">
        <label htmlFor="password" className="block text-table font-medium">
          Password
        </label>
        <Input
          id="password"
          type="password"
          name="password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          autoComplete="current-password"
          required
          disabled={login.isPending}
          aria-invalid={login.isError || undefined}
        />
      </div>

      {login.isError ? (
        <p
          role="alert"
          className="bg-danger-soft text-danger-foreground flex items-start gap-2 rounded-control px-3 py-2 text-table"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {describeError(login.error)}
        </p>
      ) : null}

      <Button
        type="submit"
        className="w-full"
        disabled={login.isPending || !email || !password}
      >
        {login.isPending ? (
          <>
            <LoaderCircle className="animate-spin" aria-hidden="true" />
            Signing in…
          </>
        ) : (
          "Sign in"
        )}
      </Button>
    </form>
  );
}
