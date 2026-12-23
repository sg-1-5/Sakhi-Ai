import LoginForm from "./login-form";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ registered?: string }> }) {
  const registered = (await searchParams).registered === "1";
  return <LoginForm registered={registered} />;
}
