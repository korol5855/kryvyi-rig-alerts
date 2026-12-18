const ENDPOINT = "https://www.drv.gov.ua/ords/svc/personal/API/Opendata";
const SOAP_NS = "http://www.w3.org/2003/05/soap-envelope";
const DRV_NS = "http://www.drv.gov.ua/";

function xmlResponse(body, status = 200) {
  return new Response(body, {
    status,
    headers: {
      "Content-Type": "application/xml; charset=utf-8",
      "Cache-Control": "public, max-age=1800, s-maxage=21600",
      "X-Content-Type-Options": "nosniff"
    }
  });
}

export async function onRequestGet({ request }) {
  const url = new URL(request.url);
  const op = url.searchParams.get("op");
  let body = "";

  if (op === "regions") {
    body = "<drv:GetRegionsService />";
  } else if (op === "settlements") {
    const regionId = url.searchParams.get("regionId") || "";
    if (!/^\d{1,8}$/.test(regionId)) return Response.json({ error: "Invalid regionId" }, { status: 400 });
    body = "<drv:GetATO><drv:ATOParams><drv:Reg_ID>" + regionId + "</drv:Reg_ID></drv:ATOParams></drv:GetATO>";
  } else if (op === "addresses") {
    const atoId = url.searchParams.get("atoId") || "";
    if (!/^\d{1,12}$/.test(atoId)) return Response.json({ error: "Invalid atoId" }, { status: 400 });
    body = "<drv:GetAdrReg><drv:AdrRegParams><drv:ATO_ID>" + atoId + "</drv:ATO_ID></drv:AdrRegParams></drv:GetAdrReg>";
  } else {
    return Response.json({ error: "Unsupported operation" }, { status: 400 });
  }

  const envelope = '<?xml version="1.0" encoding="UTF-8"?>' +
    '<soap:Envelope xmlns:soap="' + SOAP_NS + '" xmlns:drv="' + DRV_NS + '">' +
    "<soap:Header/><soap:Body>" + body + "</soap:Body></soap:Envelope>";

  try {
    const upstream = await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "text/xml;charset=UTF-8", "Accept": "text/xml" },
      body: envelope,
      signal: AbortSignal.timeout(15000)
    });
    const responseText = await upstream.text();
    if (!upstream.ok) return xmlResponse(responseText || "<error>Address registry unavailable</error>", 502);
    return xmlResponse(responseText);
  } catch (error) {
    return Response.json({ error: "Address registry request failed", detail: String(error?.message || error) }, { status: 502 });
  }
}
