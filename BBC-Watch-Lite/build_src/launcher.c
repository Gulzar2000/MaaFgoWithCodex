/* Windows x64. This PE also contains a read-only Python zip application.
   No DLL injection, HTTP downloads or modification of MaaFgo are needed. */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>
#include <stdio.h>

static wchar_t exe[32768], dirpath[32768], interpreter[32768], commandline[32768];
static int error_box(const wchar_t *why) {
    MessageBoxW(NULL,why,L"BBC-Watch Lite · 羁绊轮换",MB_ICONERROR | MB_OK);
    return 1;
}
int WINAPI wWinMain(HINSTANCE h, HINSTANCE old, LPWSTR args, int show) {
    DWORD n = GetModuleFileNameW(NULL, exe, 32768);
    if (!n || n >= 15000) return error_box(L"请将程序放在较短的路径下。");
    wcscpy(dirpath,exe);
    wchar_t *end = wcsrchr(dirpath,L'\\');
    if (!end) return 1;
    *end = 0;
    const wchar_t *names[] = { L"\\python\\python.exe", L"\\..\\python\\python.exe" };
    for (int i = 0; i < 2; i++) {
        wcscpy(interpreter,dirpath);
        wcscat(interpreter,names[i]);
        if (GetFileAttributesW(interpreter) != INVALID_FILE_ATTRIBUTES) break;
        if (i == 1) return error_box(L"没有找到 MaaFgo 自带的 python 文件夹。\n请把 BBC-Watch Lite.exe 放进与 python、resource 同级的 MaaFgo 主目录再双击。");
    }
    /* -c inserts the archive path explicitly even with python3xx._pth. */
    int size = swprintf(commandline,32768,L"\"%ls\" -B -X utf8 -c \"import sys;sys.path.insert(0,sys.argv[1]);import gui_app;gui_app.main()\" \"%ls\"",interpreter,exe);
    if (size < 1) return error_box(L"路径过长。");
    STARTUPINFOW si = {0}; si.cb = sizeof(si);
    PROCESS_INFORMATION pi = {0};
    if (!CreateProcessW(interpreter,commandline,NULL,NULL,FALSE,CREATE_NO_WINDOW,NULL,dirpath,&si,&pi))
        return error_box(L"无法启动内置 Python。可使用源码包里的 01_启动.bat 查看原因。");
    CloseHandle(pi.hThread);
    WaitForSingleObject(pi.hProcess,INFINITE);
    DWORD status = 1;
    GetExitCodeProcess(pi.hProcess,&status);
    CloseHandle(pi.hProcess);
    if (status) return error_box(L"面板未正常退出。可双击 源码包里的 01_启动.bat 显示错误，或使用源码包的兼容网页版。");
    return 0;
}
