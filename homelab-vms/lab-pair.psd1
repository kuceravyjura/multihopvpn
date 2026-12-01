# The lab pair that lab-build builds (runbook 15): the same names and addresses as in
# ansible/inventories/home (group lab). Sizes as the servers they stand in for.
@{
    Nodes = @(
        @{ Name = 'vm-entry'; Ip = '192.168.0.71'; MemoryMB = 512;  Cpu = 1 }   # Server 1: entry
        @{ Name = 'vm-exit';  Ip = '192.168.0.72'; MemoryMB = 1024; Cpu = 1 }   # Server 2: exit
    )
}
