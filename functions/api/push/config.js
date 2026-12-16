export async function onRequestGet({ env }) {
  const configured = Boolean(env.PUSH_SUBSCRIPTIONS && env.VAPID_PUBLIC_KEY && env.VAPID_PRIVATE_KEY && env.PUSH_NOTIFY_SECRET);
  return Response.json({
    enabled: configured,
    publicKey: env.VAPID_PUBLIC_KEY || ""
  }, {
    headers: { "Cache-Control": "no-store" }
  });
}
