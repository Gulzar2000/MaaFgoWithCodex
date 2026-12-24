"""Read-only, per-run Windows log. No ADB access or second BBC poller."""
import base64
import contextvars
import json
import queue
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

_current = contextvars.ContextVar("battle_log", default=None)

# Windows PowerShell ships with WinForms, including on hosts without tkinter.
# Only this fixed program is executed. All variable text arrives as JSON on stdin.
_WINDOW = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$form = New-Object Windows.Forms.Form
$form.Text = 'BBC-Watch · 实时日志'
$form.Size = New-Object Drawing.Size(570,410)
$form.MinimumSize = New-Object Drawing.Size(490,310)
$form.BackColor = [Drawing.ColorTranslator]::FromHtml('#101925')
$form.ForeColor = [Drawing.Color]::White
$form.Font = New-Object Drawing.Font('Microsoft YaHei UI',10)
$form.TopMost = $true
function New-LogControl($type,$y,$height) {
    $control = New-Object "Windows.Forms.$type"
    $control.SetBounds(14,$y,$form.ClientSize.Width-28,$height)
    $control.Anchor = 'Top,Left,Right'
    $form.Controls.Add($control)
    return $control
}
$header = New-LogControl Label 12 32
$header.Font = New-Object Drawing.Font('Microsoft YaHei UI',14,[Drawing.FontStyle]::Bold)
$header.AutoEllipsis = $true
$info = New-LogControl Label 48 26
$pin = New-LogControl CheckBox 76 25
$pin.Text = '置顶     ·     关闭此窗口不会停止刷本'
$pin.Checked = $true
$pin.Add_CheckedChanged({$form.TopMost=$pin.Checked})
$box = New-LogControl RichTextBox 110 ($form.ClientSize.Height-124)
$box.Anchor = 'Top,Bottom,Left,Right'
$box.ReadOnly = $true
$box.DetectUrls = $false
$box.BorderStyle = 'None'
$box.BackColor = [Drawing.ColorTranslator]::FromHtml('#162337')
$box.ForeColor = [Drawing.Color]::AliceBlue
$reader = New-Object IO.StreamReader([Console]::OpenStandardInput(),[Text.Encoding]::UTF8)
$script:nextLine = $reader.ReadLineAsync()
$timer = New-Object Windows.Forms.Timer
$timer.Interval = 250
$timer.Add_Tick({
    for ($i=0; $i -lt 40 -and $script:nextLine.IsCompleted; $i++) {
        $line = $script:nextLine.Result
        if ($null -eq $line) {
            $timer.Stop()
            $header.Text = '监控已断开，请核对 BBC'
            $header.ForeColor = [Drawing.Color]::Salmon
            break
        }
        $m = ConvertFrom-Json -InputObject $line
        $form.Text = 'BBC-Watch · 实时日志 · ' + $m.title + ' · ' + $m.progress
        $header.Text = $m.status
        $header.ForeColor = if ($m.error) {[Drawing.Color]::Salmon} else {[Drawing.Color]::Aquamarine}
        $info.Text = $m.info
        if ($m.line) {
            if ($box.TextLength -gt 48000) { $box.Text = $box.Text.Substring(24000) }
            $box.SelectionStart = $box.TextLength
            $box.SelectionColor = if ($m.error) {[Drawing.Color]::Salmon} else {$box.ForeColor}
            $box.AppendText($m.line + [Environment]::NewLine)
            $box.ScrollToCaret()
        }
        if ($m.final) { $timer.Stop(); break }
        $script:nextLine = $reader.ReadLineAsync()
    }
})
$timer.Start()
[Windows.Forms.Application]::Run($form)
$timer.Dispose()
$reader.Dispose()
"""


class Progress:
    def __init__(self, title, total, send):
        self.title, self.total, self.send = title, total, send
        self.batch = ''
        self.done = self.end = self.count = 0
        self.status = '准备中'
        self.final = False

    def show(self, status, text='', *, error=False, final=False):
        if self.final:
            return
        self.status, self.final = status, final
        progress = f'{self.done}/{self.total}'
        line = time.strftime('%H:%M:%S  ') + str(text or status)[:600]
        self.send(dict(title=self.title, status=status, progress=progress,
                       info=f'{self.batch}     累计进度 {progress} 局',
                       line=line, error=error, final=final))

    def begin(self, batch, end, count):
        self.batch, self.end, self.count = batch, end, count
        self.done = end - count
        self.show('准备出击', f'{batch} · 本段 {count} 局')

    def remaining(self, left):
        if type(left) is int and 0 <= left <= self.count:
            status = f'战斗中 · 本段剩余 {left} 局' if left else '等待结算确认'
            if self.status != status or self.done != self.end-left:
                self.done = self.end-left
                self.show(status)

    def complete(self):
        self.done = self.end
        self.show('本段完成', self.batch + ' · 已确认完成')

    def finish(self, ok, reason=''):
        self.show('本次任务完成' if ok else '已暂停，请核对日志', reason,
                  error=not ok, final=True)


def current():
    return _current.get()


def remaining(left):
    panel = _current.get()
    if panel:
        panel.remaining(left)


def _launch():
    encoded = base64.b64encode(_WINDOW.encode('utf-16le')).decode('ascii')
    proc = subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-STA',
                             '-EncodedCommand',encoded], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    messages = queue.Queue(maxsize=256)

    def write():
        try:
            with proc.stdin as stream:
                while True:
                    data = messages.get()
                    if data is None:
                        break
                    stream.write((json.dumps(data)+'\n').encode('ascii'))
                    stream.flush()
        except (OSError, ValueError):
            pass  # Closing the log window must never interrupt battle control.

    thread = threading.Thread(target=write, daemon=True)
    thread.start()
    # The final report stays open after the producer closes its pipe.
    threading.Thread(target=proc.wait, daemon=True).start()

    def send(data):
        if not thread.is_alive():
            return
        try:
            messages.put_nowait(data)
        except queue.Full:
            try:
                messages.get_nowait()
            except queue.Empty:
                pass
            messages.put_nowait(data)

    def close():
        send(None)
        thread.join(timeout=1)

    return send, close


@contextmanager
def window(title, total):
    send, close = lambda data: None, lambda: None
    if sys.platform == 'win32':
        try:
            send, close = _launch()
        except OSError as exc:
            print(f'实时日志窗口不可用：{exc}', file=sys.stderr)
    panel = Progress(title, total, send)
    token = _current.set(panel)
    try:
        yield panel
    except BaseException as exc:
        panel.finish(False, str(exc) or type(exc).__name__)
        raise
    finally:
        _current.reset(token)
        if not panel.final:
            panel.finish(False, '未收到完成确认，请检查 BBC 和任务记录。')
        close()

def event_label(event):
    return {
        'pending':'启动战斗', 'ai_attached':'已接管战斗',
        'ai_recover_start':'AI 正在恢复', 'ai_recover_ok':'AI 恢复完成',
        'ai_recover_fail':'AI 恢复失败', 'network_retry':'正在重试网络',
        'burn_start':'正在整理满仓', 'burn_pending':'等待变还确认',
        'burn_complete':'变还完成', 'burn_resumed':'满仓处理后续刷',
        'dream_pending':'准备使用梦火', 'dream_complete':'梦火复核完成',
        'blue_pending':'准备使用青铜果实', 'blue_complete':'青铜果实补体完成',
        'copper_pending':'准备使用赤铜果实', 'copper_complete':'赤铜果实补体完成',
        'resume_loot':'从战利品页继续', 'bond_result':'羁绊结算完成',
    }.get(event,event)
