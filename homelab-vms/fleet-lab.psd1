# The fleet lab (ADR 0014): a Remnawave panel, two entries and two exits, on the fleet's lab range
# (192.168.0.80-99). Same names and addresses as ansible/inventories/home (group fleet).
@{
    Nodes = @(
        @{ Name = 'fleet-panel';  Ip = '192.168.0.80'; MemoryMB = 2048; Cpu = 2 }   # Remnawave panel
        @{ Name = 'fleet-entry1'; Ip = '192.168.0.81'; MemoryMB = 1024; Cpu = 1 }   # node: entry
        @{ Name = 'fleet-exit1';  Ip = '192.168.0.82'; MemoryMB = 1024; Cpu = 1 }   # node: exit
        @{ Name = 'fleet-exit2';  Ip = '192.168.0.83'; MemoryMB = 1024; Cpu = 1 }   # node: exit
        @{ Name = 'fleet-entry2'; Ip = '192.168.0.84'; MemoryMB = 1024; Cpu = 1 }   # node: entry
    )
}
