## `rb release` cannot obfuscate token-pasted macro names

A token paste that assembles a name, or a macro string quote, can change meaning after obfuscation. Rewrite the macro or set `obfuscate: false` for its file with a reason. For token pastes, `obfuscation.token-paste: preserve` keeps the component and resulting names. A double backtick that just delimits an argument is allowed.
