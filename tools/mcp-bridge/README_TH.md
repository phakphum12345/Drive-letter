# Adapter API Server บนเครื่อง local แบบไม่ค้างหน้าต่าง

## มันคืออะไร

เครื่อง local ที่แรงทำหน้าที่เป็น API server ให้โปรเจ็กต์อื่นเรียกใช้
โมเดลกับแรมอยู่เครื่อง local ส่วน Flutter หรือ Laravel บน server แค่ส่งคำถามเข้ามา

```text
Drive-letter (Flutter / Laravel)
        |  ส่งคำถาม + token
        v
adapter.py บนเครื่อง local พอร์ต 8787
        |
        v
Ollama พอร์ต 11434 โมเดล llama-16k:latest
```

## ไฟล์ในชุดนี้

- `adapter.py` ตัว API server รับ `GET /health` และ `POST /v1/chat/completions` แบบ OpenAI แล้วส่งต่อให้ Ollama
- `start_adapter.ps1` เปิด adapter เบื้องหลังแบบซ่อนหน้าต่าง ไม่ค้าง PowerShell ปิดหน้าต่างได้เลย
- `stop_adapter.ps1` หยุด adapter
- `status_adapter.ps1` เช็กว่าฟังพอร์ต 8787 อยู่ไหม ยิง health ให้ และโชว์ log ล่าสุด
- `install_autostart.ps1` ตั้งให้เปิดเองทุกครั้งที่ล็อกอิน Windows
- `uninstall_autostart.ps1` เอาตัวเปิดอัตโนมัติออก
- `adapter.log` กับ `adapter.err.log` จะถูกสร้างตอนรัน
- `adapter.pid` เก็บเลข process ไว้ให้สคริปต์หยุดใช้

## วิธีใช้

1. แตกไฟล์ชุดนี้ไปวางที่ `C:\Users\phakp\mcp-bridge`
2. ถ้ามีหน้าต่างเดิมที่ `python adapter.py` ค้างอยู่ กด Ctrl+C ปิดก่อน
3. เปิด PowerShell ที่โฟลเดอร์นั้น แล้วรัน:

```powershell
powershell -ExecutionPolicy Bypass -File .\start_adapter.ps1
```

4. ทดสอบ ไม่ค้าง เพราะใส่เวลารอสูงสุด 5 วินาที:

```powershell
curl.exe --max-time 5 http://127.0.0.1:8787/health -H "Authorization: Bearer <ADAPTER_TOKEN>"
```

ถ้าออก `{"ok": true, "model": "llama-16k:latest", ...}` คือใช้ได้แล้ว

5. เช็กสถานะรวม log:

```powershell
powershell -ExecutionPolicy Bypass -File .\status_adapter.ps1
```

6. หยุด:

```powershell
powershell -ExecutionPolicy Bypass -File .\stop_adapter.ps1
```

7. ให้เปิดเองตอนล็อกอิน:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_autostart.ps1
```

## ทดสอบถามโมเดลผ่าน adapter

```powershell
$body = @{ model = 'llama-16k:latest'; messages = @(@{ role = 'user'; content = 'say hi' }) } | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8787/v1/chat/completions -Headers @{ Authorization = 'Bearer <ADAPTER_TOKEN>' } -ContentType 'application/json' -Body $body
```

## ต่อกับ Drive-letter

ตั้งค่าในโปรเจ็กต์ฝั่งที่เรียกใช้:

- Base URL: `http://127.0.0.1:8787/v1` ถ้าเรียกจากเครื่องเดียวกัน
- API key: `<ADAPTER_TOKEN>` ควรเปลี่ยนเป็นรหัสของตัวเอง
- Model: `llama-16k:latest`

ถ้าเรียกจากเครื่องอื่นในวง LAN เดียวกัน ต้องแก้ `ADAPTER_HOST` ใน `start_adapter.ps1` จาก `127.0.0.1` เป็น `0.0.0.0` แล้วอนุญาตพอร์ต 8787 ใน Windows Firewall จากนั้นใช้ IP เครื่อง local แทน เช่น `http://192.168.1.50:8787/v1`

ถ้า backend อยู่บน server นอกบ้าน มันเรียกเข้ามาเครื่อง local ตรงๆ ไม่ได้ ต้องผ่าน VPN เช่น Tailscale หรือ tunnel ก่อน อย่าเปิดพอร์ตออกอินเทอร์เน็ตตรงๆ

## เปลี่ยน token

แก้คำว่า `<ADAPTER_TOKEN>` ให้ตรงกันสามที่ คือ `start_adapter.ps1`, `status_adapter.ps1` และฝั่งโปรเจ็กต์ที่เรียกใช้

## ข้อควรระวัง

- ตัวนี้เปิดเฉพาะโมเดลให้ถามตอบเท่านั้น ไม่มีเครื่องมือแก้ไฟล์หรือรันคำสั่ง
- ตัว agent ที่แก้ไฟล์และรันคำสั่งได้ เก็บไว้ใช้ local อย่างเดียว ห้าม expose ออกเครือข่าย
- แรมหนักอยู่ที่ Ollama บนเครื่อง local ตัว adapter กินแรมน้อยมาก
- ถ้า health ออก `ok: false` แปลว่า Ollama ยังไม่เปิด หรือโมเดลยังไม่พร้อม ให้เปิด Ollama ก่อน

