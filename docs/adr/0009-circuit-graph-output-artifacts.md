# Loaded outputs and file lifetime

An output's path records where the solver wrote it. Reading declared outputs before cleanup lets graph users keep loaded data without retaining temporary files. Multiple names for the same CSV share the frame. A caller who needs independent edits copies the frame, and a caller who needs the files requests retention.
