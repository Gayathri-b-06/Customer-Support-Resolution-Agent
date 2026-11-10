import { Eye, EyeOff, PackageCheck, ShieldCheck, UploadCloud } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useRef } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "../../api/client";
import { useLogin } from "../../api/hooks";
import { Button } from "../../components/Button";
import { TextField } from "../../components/TextField";
import { RobotMark } from "../../components/Header";
import { homeForRole, safeReturnTarget, targetForRole } from "./routeSafety";

function LoginIllustration() {
  return <svg className="login-illustration" viewBox="0 0 440 300" role="img" aria-label="A support assistant helping with orders on a laptop">
    <path d="M47 259c54-34 93-38 143-20 58 21 118 19 206-10v46H47z" fill="var(--color-primary-100)" />
    <rect x="226" y="131" width="151" height="102" rx="9" fill="var(--color-surface)" stroke="var(--color-primary-700)" strokeWidth="4" />
    <path d="M213 239h176l-12 15H225z" fill="var(--color-primary-600)" />
    <rect x="245" y="148" width="113" height="66" rx="4" fill="var(--color-primary-50)" />
    <circle cx="80" cy="219" r="46" fill="var(--color-primary-100)" />
    <path d="M51 213a29 29 0 0 1 58 0v35H51z" fill="var(--color-surface)" stroke="var(--color-primary-700)" strokeWidth="4" />
    <path d="M45 211a8 8 0 1 0 0 16h7m56-16a8 8 0 1 1 0 16h-7" fill="none" stroke="var(--color-primary-600)" strokeWidth="5" />
    <circle cx="70" cy="220" r="3" fill="var(--color-primary-700)" /><circle cx="91" cy="220" r="3" fill="var(--color-primary-700)" />
    <path d="M72 235h17M64 249l-18 22m58-22 18 22" stroke="var(--color-primary-700)" strokeWidth="4" strokeLinecap="round" />
    <path d="M125 185c24-34 52-43 85-32" fill="none" stroke="var(--color-primary-500)" strokeWidth="4" strokeDasharray="7 9" />
    <circle cx="215" cy="151" r="10" fill="var(--color-status-success-bg)" stroke="var(--color-status-success-text)" strokeWidth="3" />
  </svg>;
}

export function LoginPage() {
  const login = useLogin();
  const location = useLocation();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string>();
  const [emailError, setEmailError] = useState<string>();
  const [passwordError, setPasswordError] = useState<string>();
  const submitting = useRef(false);
  const from = safeReturnTarget((location.state as { from?: unknown } | null)?.from);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (login.isPending || submitting.current) return;
    submitting.current = true;
    setError(undefined);
    setEmailError(undefined);
    setPasswordError(undefined);
    try {
      const user = await login.mutateAsync({ email, password });
      setPassword("");
      navigate(from && targetForRole(from, user.role) ? from : homeForRole(user.role), { replace: true });
    } catch (cause) {
      if (cause instanceof ApiError && cause.message === "Invalid email or password") {
        setError(cause.message);
      } else {
        setError("We couldn’t sign you in right now. Please try again.");
      }
    } finally {
      submitting.current = false;
    }
  }

  return <main className="login-page" id="main-content">
    <a className="skip-link" href="#welcome-title">Skip to sign in form</a>
    <section className="login-intro" aria-labelledby="login-brand-title">
      <div className="login-brand"><RobotMark /><div><h1 id="login-brand-title">Customer Support<br />Resolution Agent</h1><p>AI-powered support for your orders, refunds and damaged items.</p></div></div>
      <LoginIllustration />
      <ul className="feature-list">
        <li><PackageCheck aria-hidden="true" /><span><strong>Track orders</strong><small>Get real-time updates</small></span></li>
        <li><ShieldCheck aria-hidden="true" /><span><strong>Request refunds</strong><small>With policy checks</small></span></li>
        <li><UploadCloud aria-hidden="true" /><span><strong>Report damaged items</strong><small>With evidence upload</small></span></li>
      </ul>
    </section>
    <section className="login-form-panel" aria-labelledby="welcome-title">
      <div className="login-card">
        <h2 id="welcome-title">Welcome back!</h2>
        <p>Sign in to manage your orders and support requests.</p>
        <form onSubmit={(event) => void submit(event)}>
      <TextField label="Email" type="email" name="email" autoComplete="username" required value={email} onInvalid={() => setEmailError("Enter a valid email address.")} onChange={(event) => { setEmail(event.target.value); setEmailError(undefined); }} error={emailError} />
          <div className="password-label-row"><label htmlFor="password">Password</label><span className="unavailable" title="Password recovery is not available yet">Forgot password?</span></div>
          <div className="password-input-wrap">
            <input id="password" name="password" type={showPassword ? "text" : "password"} autoComplete="current-password" required value={password} aria-invalid={passwordError !== undefined} aria-describedby={passwordError ? "password-error" : undefined} onInvalid={() => setPasswordError("Enter your password.")} onChange={(event) => { setPassword(event.target.value); setPasswordError(undefined); }} />
            <button type="button" className="password-toggle" aria-label={showPassword ? "Hide password" : "Show password"} onClick={() => setShowPassword((visible) => !visible)}>{showPassword ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}</button>
          </div>
          {passwordError && <p className="field-error" id="password-error">{passwordError}</p>}
          {error && <p className="form-error" role="alert">{error}</p>}
          <Button type="submit" className="login-submit" disabled={login.isPending || submitting.current}>{login.isPending || submitting.current ? "Signing in…" : "Sign in"}</Button>
        </form>
        <p className="signup-note">Don’t have an account? <span className="unavailable" title="Sign up is not available yet">Sign up</span></p>
        <p className="unavailable-note">Password recovery and new account registration are not available yet.</p>
      </div>
    </section>
  </main>;
}
