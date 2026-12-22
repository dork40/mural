"""The few OpenGL calls the shader wallpaper makes, straight from the driver.

PyOpenGL covers all of OpenGL and keeps about 11 MB in memory for it; Mural uses some forty calls.
Names and results are the same as in PyOpenGL's `GL`. Set MURAL_GL_DEBUG=1 to check for errors
after every call (slow: it makes the graphics card wait).
"""
import ctypes
import os
from ctypes import POINTER, byref, c_char_p, c_float, c_int, c_uint, c_void_p

GL_TRIANGLES = 0x0004
GL_COLOR_BUFFER_BIT = 0x4000
GL_VIEWPORT = 0x0BA2
GL_TEXTURE_2D = 0x0DE1
GL_UNSIGNED_BYTE = 0x1401
GL_RGBA = 0x1908
GL_RGBA8 = 0x8058
GL_LINEAR = 0x2601
GL_TEXTURE_MAG_FILTER = 0x2800
GL_TEXTURE_MIN_FILTER = 0x2801
GL_FRAGMENT_SHADER = 0x8B30
GL_VERTEX_SHADER = 0x8B31
GL_COMPILE_STATUS = 0x8B81
GL_LINK_STATUS = 0x8B82
GL_INFO_LOG_LENGTH = 0x8B84
GL_DRAW_FRAMEBUFFER_BINDING = 0x8CA6
GL_READ_FRAMEBUFFER = 0x8CA8
GL_DRAW_FRAMEBUFFER = 0x8CA9
GL_COLOR_ATTACHMENT0 = 0x8CE0
GL_FRAMEBUFFER = 0x8D40

DEBUG = os.environ.get("MURAL_GL_DEBUG") == "1"

_egl = ctypes.CDLL("libEGL.so.1")            # GTK 4 draws through EGL, so it is always there
_egl.eglGetProcAddress.restype = c_void_p
_egl.eglGetProcAddress.argtypes = [c_char_p]


def load(name, result, *args):
    """The driver's function `name`. Pointer arguments also take None and byref()."""
    address = _egl.eglGetProcAddress(name.encode())
    if not address:
        raise ImportError(f"the OpenGL driver has no {name}")
    call = ctypes.CFUNCTYPE(result, *args)(address)
    if DEBUG and name != "glGetError":
        call.errcheck = lambda value, _func, _args: _check(name, value)
    return call


def _check(name, value):
    if error := _get_error():
        raise RuntimeError(f"{name}: OpenGL error 0x{error:04x}")
    return value


_get_error = load("glGetError", c_uint)

_ints, _uints = POINTER(c_int), POINTER(c_uint)

glAttachShader = load("glAttachShader", None, c_uint, c_uint)
glBindFramebuffer = load("glBindFramebuffer", None, c_uint, c_uint)
glBindTexture = load("glBindTexture", None, c_uint, c_uint)
glBindVertexArray = load("glBindVertexArray", None, c_uint)
glBlitFramebuffer = load("glBlitFramebuffer", None, *[c_int] * 8, c_uint, c_uint)
glClear = load("glClear", None, c_uint)
glClearColor = load("glClearColor", None, *[c_float] * 4)
glCompileShader = load("glCompileShader", None, c_uint)
glCreateProgram = load("glCreateProgram", c_uint)
glCreateShader = load("glCreateShader", c_uint, c_uint)
glDeleteProgram = load("glDeleteProgram", None, c_uint)
glDeleteShader = load("glDeleteShader", None, c_uint)
glDrawArrays = load("glDrawArrays", None, c_uint, c_int, c_int)
glFramebufferTexture2D = load("glFramebufferTexture2D", None, c_uint, c_uint, c_uint, c_uint, c_int)
glLinkProgram = load("glLinkProgram", None, c_uint)
glTexImage2D = load("glTexImage2D", None, c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p)
glTexParameteri = load("glTexParameteri", None, c_uint, c_uint, c_int)
glUniform1f = load("glUniform1f", None, c_int, c_float)
glUniform3f = load("glUniform3f", None, c_int, c_float, c_float, c_float)
glUseProgram = load("glUseProgram", None, c_uint)
glViewport = load("glViewport", None, *[c_int] * 4)

_get_integerv = load("glGetIntegerv", None, c_uint, _ints)
_get_shaderiv = load("glGetShaderiv", None, c_uint, c_uint, _ints)
_get_programiv = load("glGetProgramiv", None, c_uint, c_uint, _ints)
_shader_log = load("glGetShaderInfoLog", None, c_uint, c_int, _ints, c_char_p)
_program_log = load("glGetProgramInfoLog", None, c_uint, c_int, _ints, c_char_p)
_shader_source = load("glShaderSource", None, c_uint, c_int, POINTER(c_char_p), _ints)
_uniform_location = load("glGetUniformLocation", c_int, c_uint, c_char_p)


def glGetIntegerv(what):
    if what == GL_VIEWPORT:
        four = (c_int * 4)()
        _get_integerv(what, four)
        return tuple(four)
    value = c_int()
    _get_integerv(what, byref(value))
    return value.value


def glShaderSource(shader, source):
    data = source.encode()
    _shader_source(shader, 1, byref(c_char_p(data)), byref(c_int(len(data))))


def glGetUniformLocation(program, name):
    return _uniform_location(program, name.encode())


def _status(get):
    def status(thing, what):
        value = c_int()
        get(thing, what, byref(value))
        return value.value
    return status


glGetShaderiv = _status(_get_shaderiv)
glGetProgramiv = _status(_get_programiv)


def _log(get_status, get_log):
    def log(thing):
        size = max(1, get_status(thing, GL_INFO_LOG_LENGTH))
        text = ctypes.create_string_buffer(size)
        get_log(thing, size, None, text)
        return text.value
    return log


glGetShaderInfoLog = _log(glGetShaderiv, _shader_log)
glGetProgramInfoLog = _log(glGetProgramiv, _program_log)


def _make(name):
    call = load(name, None, c_int, _uints)

    def make(_one):
        value = c_uint()
        call(1, byref(value))
        return value.value
    return make


def _drop(name):
    call = load(name, None, c_int, _uints)
    return lambda count, names: call(count, (c_uint * count)(*names))


glGenFramebuffers, glDeleteFramebuffers = _make("glGenFramebuffers"), _drop("glDeleteFramebuffers")
glGenTextures, glDeleteTextures = _make("glGenTextures"), _drop("glDeleteTextures")
glGenVertexArrays, glDeleteVertexArrays = _make("glGenVertexArrays"), _drop("glDeleteVertexArrays")
