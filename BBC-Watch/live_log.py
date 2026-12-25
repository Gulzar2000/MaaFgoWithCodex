"""Windows live log window with optional pause-after-battle / resume control."""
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
$form.Size = New-Object Drawing.Size(570,430)
$form.MinimumSize = New-Object Drawing.Size(490,340)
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
$info = New-LogControl Label 48 24
$stats = New-LogControl Label 74 22
$stats.Font = New-Object Drawing.Font('Microsoft YaHei UI',9.5)
$stats.ForeColor = [Drawing.ColorTranslator]::FromHtml('#b8d4f4')
$stats.AutoEllipsis = $true
$pin = New-LogControl CheckBox 100 25
$pin.SetBounds(14,100,$form.ClientSize.Width-190,25)
$pin.Text = '置顶     ·     关闭此窗口不会停止刷本'
$pin.Checked = $true
$pin.Add_CheckedChanged({$form.TopMost=$pin.Checked})
$pauseBtn = New-Object Windows.Forms.Button
$pauseBtn.SetBounds($form.ClientSize.Width-168,96,154,30)
$pauseBtn.Anchor = 'Top,Right'
$pauseBtn.FlatStyle = 'Flat'
$pauseBtn.FlatAppearance.BorderSize = 0
$pauseBtn.Cursor = [Windows.Forms.Cursors]::Hand
$pauseBtn.Font = New-Object Drawing.Font('Microsoft YaHei UI',9,[Drawing.FontStyle]::Bold)
$pauseBtn.Visible = $false
$form.Controls.Add($pauseBtn)
$script:pauseState = 'hidden'
$script:baseElapsed = 0.0
$script:syncAt = [DateTime]::Now
$script:timerRunning = $false
$script:sessionDone = 0
$script:targetRuns = 0
$script:lastStatsSec = -1
function Format-Span($sec) {
    $s = [int][Math]::Max(0, [Math]::Floor([double]$sec))
    $ts = [TimeSpan]::FromSeconds($s)
    $h = [int][Math]::Floor($ts.TotalHours)
    return ('{0:D2}:{1:D2}:{2:D2}' -f $h, $ts.Minutes, $ts.Seconds)
}
function Update-Stats($force) {
    $elapsed = $script:baseElapsed + $(if ($script:timerRunning) { ([DateTime]::Now - $script:syncAt).TotalSeconds } else { 0.0 })
    $secInt = [int][Math]::Floor([Math]::Max(0.0, $elapsed))
    if (-not $force -and $secInt -eq $script:lastStatsSec) { return }
    $script:lastStatsSec = $secInt
    $text = '已刷 ' + (Format-Span $elapsed)
    if ($script:targetRuns -gt 0 -and $script:sessionDone -ge $script:targetRuns) {
        $text += '  ·  目标已完成'
    } elseif ($script:sessionDone -gt 0 -and $script:targetRuns -gt $script:sessionDone) {
        $avg = $elapsed / $script:sessionDone
        $remRuns = $script:targetRuns - $script:sessionDone
        $remSec = $avg * $remRuns
        $eta = [DateTime]::Now.AddSeconds($remSec)
        $etaStr = if ($eta.Date -eq [DateTime]::Today) { $eta.ToString('HH:mm') } else { $eta.ToString('MM-dd HH:mm') }
        $text += ('  ·  约 {0}s/局  ·  剩余约 {1}（预计 {2} 结束）' -f [int][Math]::Round($avg), (Format-Span $remSec), $etaStr)
    } else {
        $text += '  ·  预计结束 计算中…'
    }
    $stats.Text = $text
}
$pauseBtn.Add_Click({
    if ($script:pauseState -eq 'running') {
        $script:pauseState = 'pending'
        $pauseBtn.Text = '取消暂停'
        $pauseBtn.BackColor = [Drawing.ColorTranslator]::FromHtml('#b45309')
        [Console]::WriteLine('pause')
        [Console]::Out.Flush()
    } elseif ($script:pauseState -eq 'pending') {
        [Console]::WriteLine('cancel_pause')
        [Console]::Out.Flush()
    } elseif ($script:pauseState -eq 'paused') {
        [Console]::WriteLine('resume')
        [Console]::Out.Flush()
    }
})
$box = New-LogControl RichTextBox 134 ($form.ClientSize.Height-148)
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
            $script:timerRunning = $false
            Update-Stats $true
            $header.Text = '监控已断开，请核对 BBC'
            $header.ForeColor = [Drawing.Color]::Salmon
            $pauseBtn.Enabled = $false
            break
        }
        $m = ConvertFrom-Json -InputObject $line
        $ps = if ($m.PSObject.Properties['pause_state']) { [string]$m.pause_state } else { 'hidden' }
        $script:pauseState = $ps
        if ($m.PSObject.Properties['elapsed_sec']) { $script:baseElapsed = [double]$m.elapsed_sec }
        if ($m.PSObject.Properties['session_done']) { $script:sessionDone = [int]$m.session_done }
        if ($m.PSObject.Properties['target_runs']) { $script:targetRuns = [int]$m.target_runs }
        $script:timerRunning = if ($m.PSObject.Properties['timer_running']) { [bool]$m.timer_running } else { -not [bool]$m.final }
        $script:syncAt = [DateTime]::Now
        Update-Stats $true
        if ($ps -eq 'hidden') {
            $pauseBtn.Visible = $false
        } elseif ($ps -eq 'running') {
            $pauseBtn.Visible = $true
            $pauseBtn.Enabled = -not [bool]$m.final
            $pauseBtn.Text = '本局后暂停'
            $pauseBtn.BackColor = [Drawing.ColorTranslator]::FromHtml('#2b4162')
            $pauseBtn.ForeColor = [Drawing.Color]::White
        } elseif ($ps -eq 'pending') {
            $pauseBtn.Visible = $true
            $pauseBtn.Enabled = -not [bool]$m.final
            $pauseBtn.Text = '取消暂停'
            $pauseBtn.BackColor = [Drawing.ColorTranslator]::FromHtml('#b45309')
            $pauseBtn.ForeColor = [Drawing.Color]::White
        } elseif ($ps -eq 'paused') {
            $pauseBtn.Visible = $true
            $pauseBtn.Enabled = -not [bool]$m.final
            $pauseBtn.Text = '继续刷本'
            $pauseBtn.BackColor = [Drawing.ColorTranslator]::FromHtml('#047857')
            $pauseBtn.ForeColor = [Drawing.Color]::White
        }
        $form.Text = 'BBC-Watch · 实时日志 · ' + $m.title + ' · ' + $m.progress
        $header.Text = $m.status
        $header.ForeColor = if ($m.error) {[Drawing.Color]::Salmon} elseif ($ps -eq 'paused' -or $ps -eq 'pending') {[Drawing.Color]::Gold} else {[Drawing.Color]::Aquamarine}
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
    Update-Stats $false
})
$timer.Start()
[Windows.Forms.Application]::Run($form)
$timer.Dispose()
$reader.Dispose()
"""


class Progress:
    def __init__(self, title, total, send, *, allow_pause=False, target_runs=None):
        self.title, self.total, self.send = title, total, send
        self.target_runs = int(total) if target_runs is None else max(0, int(target_runs))
        self.batch = ''
        self.done = self.end = self.count = 0
        self.status = '准备中'
        self._last_status = '准备中'
        self.final = False
        self._lock = threading.Lock()
        self._resume_event = threading.Event()
        self.allow_pause = bool(allow_pause)
        self.pause_state = 'running' if allow_pause else 'hidden'
        self._window_closed = False
        self._session_done = 0
        self._seg_last_left = None
        self._active_elapsed = 0.0
        self._active_since = time.monotonic()

    def _elapsed_now(self):
        return self._active_elapsed + (
            (time.monotonic() - self._active_since) if self._active_since is not None else 0.0
        )

    def set_target_runs(self, n):
        with self._lock:
            self.target_runs = max(0, int(n))

    def show(self, status, text='', *, error=False, final=False):
        with self._lock:
            if self.final:
                return
            self.status, self.final = status, final
            if final and self._active_since is not None:
                self._active_elapsed = self._elapsed_now()
                self._active_since = None
            if self.pause_state == 'running' and not error and not final:
                self._last_status = status
            pause_state = self.pause_state
            progress = f'{self.done}/{self.total}'
            line = time.strftime('%H:%M:%S  ') + str(text or status)[:600]
            payload = dict(title=self.title, status=status, progress=progress,
                           info=f'{self.batch}     累计进度 {progress} 局',
                           line=line, error=error, final=final,
                           pause_state=pause_state,
                           elapsed_sec=round(self._elapsed_now(), 2),
                           session_done=self._session_done,
                           target_runs=self.target_runs,
                           timer_running=(not final and pause_state != 'paused'))
        self.send(payload)

    def handle_command(self, cmd):
        cmd = (cmd or '').strip()
        if cmd == 'pause':
            with self._lock:
                if self.final or self.pause_state != 'running':
                    return
                self.pause_state = 'pending'
            self.show('等待本局结束后暂停…', '已请求在本局战斗结束后暂停并交由人工操作')
        elif cmd == 'cancel_pause':
            with self._lock:
                if self.final or self.pause_state != 'pending':
                    return
                self.pause_state = 'running'
                restore = self._last_status or '继续战斗中'
            self.show(restore, '已取消暂停请求')
        elif cmd == 'resume':
            with self._lock:
                if self.pause_state != 'paused':
                    return
            self._resume_event.set()
        elif cmd == 'closed':
            with self._lock:
                self._window_closed = True
                wake = self.pause_state == 'paused'
            if wake:
                self._resume_event.set()

    def pause_requested(self):
        with self._lock:
            return self.pause_state == 'pending'

    def enter_pause(self, detail=''):
        with self._lock:
            if not self.allow_pause:
                return
            self.pause_state = 'paused'
            if self._active_since is not None:
                self._active_elapsed = self._elapsed_now()
                self._active_since = None
            self._resume_event.clear()
        self.show('已暂停 · 已交由人工操作',
                  detail or '请操作完成后回到 BBC 点开始可直接接手的界面，再点击「继续刷本」')

    def wait_resume(self, check=None, on_resume_check=None):
        while True:
            self._resume_event.wait(0.5)
            if check:
                check()
            with self._lock:
                closed = self._window_closed
            if closed:
                raise RuntimeError('实时日志窗口已关闭，任务保持暂停，请核对游戏与历史记录后重新启动')
            if not self._resume_event.is_set():
                continue
            self._resume_event.clear()
            if on_resume_check:
                ok, msg = on_resume_check()
                if not ok:
                    self.show('无法继续 · 请先就绪', msg, error=True)
                    continue
            with self._lock:
                self.pause_state = 'running'
                self._active_since = time.monotonic()
            self.show('正在恢复刷本', '已点击继续，正在恢复 BBC')
            return

    def begin(self, batch, end, count):
        with self._lock:
            self.batch, self.end, self.count = batch, end, count
            self.done = end - count
            self._seg_last_left = count
        self.show('准备出击', f'{batch} · 本段 {count} 局')

    def sync_attached(self, live_count, remaining_total):
        with self._lock:
            self._seg_last_left = live_count
            self.target_runs = max(0, int(remaining_total))
        self.remaining(live_count)

    def remaining(self, left):
        if type(left) is int and 0 <= left <= self.count:
            status = f'战斗中 · 本段剩余 {left} 局' if left else '等待结算确认'
            if self.pause_requested():
                status = f'等待本局结束后暂停… · 剩余 {left} 局' if left else '等待本局结算后暂停'
            with self._lock:
                if self._seg_last_left is not None and left < self._seg_last_left:
                    self._session_done += self._seg_last_left - left
                self._seg_last_left = left
                changed = self.status != status or self.done != self.end-left
                if changed:
                    self.done = self.end-left
            if changed:
                self.show(status)

    def complete(self):
        with self._lock:
            if self._seg_last_left is not None and self._seg_last_left > 0:
                self._session_done += self._seg_last_left
            self._seg_last_left = 0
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


def _launch(on_command=None):
    encoded = base64.b64encode(_WINDOW.encode('utf-16le')).decode('ascii')
    proc = subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-STA',
                             '-EncodedCommand',encoded], stdin=subprocess.PIPE,
                            stdout=(subprocess.PIPE if on_command is not None else subprocess.DEVNULL),
                            stderr=subprocess.DEVNULL,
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

    def read():
        try:
            with proc.stdout as stream:
                for raw in stream:
                    text = raw.decode('utf-8', errors='ignore').strip()
                    if text in ('pause', 'cancel_pause', 'resume'):
                        try:
                            on_command(text)
                        except Exception:
                            pass
        except (OSError, ValueError):
            pass
        finally:
            try:
                on_command('closed')
            except Exception:
                pass

    thread = threading.Thread(target=write, daemon=True)
    thread.start()
    if on_command is not None:
        threading.Thread(target=read, daemon=True).start()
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
def window(title, total, *, allow_pause=False, target_runs=None):
    send, close = lambda data: None, lambda: None
    panel_holder = [None]
    def on_command(cmd):
        target = panel_holder[0]
        if target is not None:
            target.handle_command(cmd)
    effective_pause = bool(allow_pause)
    if sys.platform == 'win32':
        try:
            if allow_pause:
                try:
                    send, close = _launch(on_command)
                except TypeError:
                    effective_pause = False
                    send, close = _launch()
            else:
                send, close = _launch()
        except OSError as exc:
            effective_pause = False
            print(f'实时日志窗口不可用：{exc}', file=sys.stderr)
    panel = Progress(title, total, send, allow_pause=effective_pause, target_runs=target_runs)
    panel_holder[0] = panel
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
        'any_apple_pending':'准备使用果实补体', 'any_apple_complete':'果实补体完成',
        'resume_loot':'从战利品页继续', 'bond_result':'羁绊结算完成',
        'user_paused':'已暂停（交由人工）', 'user_resumed':'人工恢复继续',
    }.get(event,event)
