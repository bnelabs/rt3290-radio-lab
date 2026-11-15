/* SPDX-License-Identifier: GPL-2.0-only
 * Inert frame layout mirrors only the reviewed helper caller chain.
 */
.text
.globl fixture_event
.type fixture_event,@function
fixture_event:
 push %rbp
 mov %rsp,%rbp
 sub $0x40,%rsp
 mov %rdi,-0x38(%rbp)
 movl $3,-0x18(%rbp)
 cmpl $3,fixture_fault(%rip)
 jne 1f
 movl $4,-0x18(%rbp)
1: call fixture_bt
.globl fixture_event_return
fixture_event_return:
 movl $0,-0x20(%rbp)
 lea -0x20(%rbp),%rdx
 mov -0x38(%rbp),%rax
 mov 0x2ecb8(%rax),%edi
 mov $0xc0046b0c,%esi
 xor %eax,%eax
 call ioctl@PLT
.globl fixture_sync_return
fixture_sync_return:
 leave
 ret
.type fixture_bt,@function
fixture_bt:
 push %rbp
 mov %rsp,%rbp
 sub $0x20,%rsp
 mov %rdi,-0x18(%rbp)
 movq $0x32900003,0x20(%rdi)
 cmpl $1,fixture_fault(%rip)
 jne 2f
 movq $0x32900004,0x20(%rdi)
2: movb $0,0x2ec6d(%rdi)
 call fixture_cfg
.globl fixture_bt_cfg_return
fixture_bt_cfg_return:
 leave
 ret
.type fixture_cfg,@function
fixture_cfg:
 push %rbp
 mov %rsp,%rbp
 sub $0x30,%rsp
 mov %rdi,-0x28(%rbp)
 add $0x2e828,%rdi
 xor %esi,%esi
 mov $600,%edx
 cmpl $4,fixture_fault(%rip)
 jne 3f
 mov $599,%edx
3: call fixture_fill
.globl fixture_cfg_clear_return
fixture_cfg_clear_return:
 mov -0x28(%rbp),%rax
 movq $0x4d71e0,0x2ea48(%rax)
 movw $0x606,0x2ea76(%rax)
 movq $1,0x2ea80(%rax)
 movl $0,0x2eb90(%rax)
 movl $0,0x2eb94(%rax)
 movq $0,0x2ebe0(%rax)
 cmpl $2,fixture_fault(%rip)
 jne 4f
 movl $1,0x2eb94(%rax)
4: leave
 ret
.type fixture_fill,@function
fixture_fill:
 push %rbp
 mov %rsp,%rbp
 sub $0x10,%rsp
 call memset@PLT
.globl fixture_fill_return
fixture_fill_return:
 leave
 ret
.globl fixture_soft
.type fixture_soft,@function
fixture_soft:
 push %rbp
 mov %rsp,%rbp
 sub $0x20,%rsp
 call fixture_cfg
.globl fixture_soft_cfg_return
fixture_soft_cfg_return:
 leave
 ret
.section .note.GNU-stack,"",@progbits
