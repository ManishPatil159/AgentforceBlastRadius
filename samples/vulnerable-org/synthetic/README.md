# SYNTHETIC demo data

Everything in this folder is **made up**. It was never deployed to an org or retrieved from one, and it holds no real names, IDs or text. It exists so the sample report shows a multi-agent org (D-035):

| Agent | Agent user | What it does |
|---|---|---|
| `Lab_Agent` | the same agent user as `Sample_Service_Agent` (`Support_Agent_Access`) | Close Case (`Close_Case`) and Get Case Status (`Get_Case_Status`). It shows a shared agent user (rule R8). |
| `Order_Help_Agent` | its own user, `order-agent-user`, with `Order_Help_Access` (Order Read only) | Order Status, which runs the user-mode Flow `Get_Order_Status` to read Order: nothing there bypasses its permissions. Track Order Shipment calls an External Service (`Shipping_Tracker`) that the tool doesn't analyze, so it is the worst case: it may read or change any object and send data out of the org (R7, D-038). |

`scripts/build_sample_snapshot.py` copies this folder into `samples/vulnerable-org/snapshot/`, gives the agents, users and permission sets fake IDs (the documented fake pattern, D-031), and lists the synthetic components in the snapshot manifest's `synthetic` field. The report labels them SYNTHETIC and says so in its footer.

Nothing here belongs in `force-app/`: it is never deployed.
