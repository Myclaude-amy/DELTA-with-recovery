# 檔案橋接回答者說明（`-m bridge:<name>`）

實驗程式用 `-m bridge:<name>` 時不呼叫任何 API：每次 LLM 查詢會寫成一個請求檔，由另一個 Claude 對話（回答者）讀取並寫回答案。這份文件是給回答者的工作規則。

## 目錄（主機路徑，容器內為 `/workspace/...`）

- 請求：`result/llm_bridge/requests/<id>.json`，內容是 `{"id", "model", "created", "messages": [...]}`。
- 回覆：`result/llm_bridge/responses/<id>.json`，內容必須是 `{"id": "<id>", "content": "<回答全文>"}`。
- 完成紀錄：程式讀到回覆後，會把兩個檔案都移到 `result/llm_bridge/done/`。

## 回答規則

1. 依 `created` 由舊到新處理，一次處理一個請求。
2. `messages` 是完整的對話：`system` 是角色設定，接著是 `user` 和 `assistant` 交替。你要扮演最後一則 `user` 訊息的回答者，只輸出那一則的回答。
3. **只能根據 `messages` 的內容作答**。不得讀取 repo 的其他檔案、ground truth、快取、其他請求或 `done/` 裡的紀錄，也不得執行程式。每個請求都要當作獨立的 API 呼叫：不參考前面請求的內容。
4. 嚴格遵守 prompt 要求的輸出格式（例如 PDDL 程式碼區塊、Python list、編號清單），不要加入格式以外的說明。
5. 用 Write 工具把回覆寫到 `responses/<id>.json`，必須是合法的 JSON：`content` 裡的換行寫成 `\n`，引號要跳脫。
6. `requests/` 裡沒有新請求時，用 Bash 的 `sleep 5` 等待，再重新列出檔案。
7. 回答完指定數量的請求，或連續等待超過指定時間都沒有新請求時，就結束，並回報處理了哪些 `<id>`。

## 限制

- 程式等待單一回覆最多 1 小時（`LLM_BRIDGE_TIMEOUT`）。逾時就以 exit 3 停止，之後用 `--resume` 續跑。
- 回答者不得修改 `requests/` 和 `done/` 裡的檔案。

## 自動回答者（建議用法）

`scripts/bridge_responder.sh` 在主機上執行，每個請求開一個全新的 `claude -p` 對話：不給工具、不連 MCP、不載入設定，工作目錄是空的，也不保存 session，所以每次呼叫彼此獨立，和 API 呼叫一樣。請求裡的 system 訊息會取代 Claude Code 原本的系統提示；多輪對話則把前面的輪次引用在同一個 prompt 中。每次的原始輸出（含 token 用量）存在 `meta/<id>.json`。限制：無法設定 temperature。

```bash
BRIDGE_MODEL=<模型 ID> bash scripts/bridge_responder.sh result/llm_bridge
```
