# ShopAssist Demo

1. Start Ollama and make sure `qwen2.5:7b` and `nomic-embed-text` are installed.
2. From the project root, run `.\run_all.ps1` to prepare the synthetic database and RAG data and start both services.
   This script reseeds the synthetic database, so do not rerun it after making demo changes you want to keep. To start
   services without reseeding, use the separate commands in the README.
3. Open `http://localhost:5173` and click **Need a hand?**.
4. Choose a demo customer and select the delivered electronics order.
5. Say `The item is defective` and choose **Refund**.
6. Choose **Original payment** and confirm the refund ID and `3-5 business days` timeline.
7. Click **New chat**, select the same order, report `damaged`, choose **Exchange**, then choose **UPS drop-off**.
8. Expand **Agent activity** to show the eligibility, return-method, and exchange tool calls.
9. Open a final new chat, ask a policy question, or say `no, nothing else` to see the closing state.

## Address change check

Start a chat for shipped order `1005` and ask to change its delivery address. The seeded order has no order-level address, so the address tool falls back to the customer's saved profile address and shows that first. Ask `Where is my package?` while the address flow is pending to verify it answers without treating the question as an address, then enter a full updated address and confirm the success reply. The order and customer records are both updated; verify the order with `Invoke-RestMethod http://localhost:8000/orders/1/1005`.

Useful checks:

```powershell
Invoke-RestMethod http://localhost:8000/health
.\.venv\Scripts\python.exe -m pytest -q
```

Expected health output has `status: ok`, `ollama: ok`, and `database: ok`. If a dependency is missing, the API returns a friendly message and writes details to `logs/shopassist.log`.
