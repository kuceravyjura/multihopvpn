# ADR 0014 step 2: the Remnawave spike. A panel and three nodes (one entry, two exits) on the
# fleet's lab range (192.168.0.80-99). Throwaway: removed when the spike is written up.
@{
    Nodes = @(
        @{ Name = 'rw-panel'; Ip = '192.168.0.80'; MemoryMB = 2048; Cpu = 2 }   # Remnawave panel
        @{ Name = 'rw-entry'; Ip = '192.168.0.81'; MemoryMB = 1024; Cpu = 1 }   # node: entry
        @{ Name = 'rw-exit1'; Ip = '192.168.0.82'; MemoryMB = 1024; Cpu = 1 }   # node: exit 1
        @{ Name = 'rw-exit2'; Ip = '192.168.0.83'; MemoryMB = 1024; Cpu = 1 }   # node: exit 2
    )
}
