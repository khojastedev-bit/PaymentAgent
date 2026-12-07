const origin = "http://127.0.0.1:5601";

async function post(path, body) {
    const response = await fetch(origin + path, {
        method: "POST",
        headers: { "kbn-xsrf": "paymentagent-setup", "Content-Type": "application/json" },
        body: JSON.stringify(body)
    });
    if (!response.ok) {
        throw new Error(`Kibana setup failed: ${response.status} ${await response.text()}`);
    }
    return response.json();
}

await post("/api/data_views/data_view", {
    data_view: {
        id: "paymentagent-logs",
        title: "paymentagent-logs-*",
        name: "PaymentAgent logs",
        timeFieldName: "@timestamp",
        allowNoIndex: true
    },
    override: true
});
await post("/api/data_views/default", { data_view_id: "paymentagent-logs", force: true });
console.log(JSON.stringify({ status: "ready", dataView: "paymentagent-logs" }));
