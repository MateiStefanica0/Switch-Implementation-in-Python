#!/usr/bin/python3
import sys
import struct
import wrapper
import threading
import time
from wrapper import recv_from_any_link, send_to_link, get_switch_mac, get_interface_name

MAC_Table = {} # CAM table is a dict
# mac -> [port, vlan_id]

TPID = 0x8200

STP_TIME_WINDOW = 5
STP_TIME_FOR_RESENDING = 3

BRIDGE_PRIORIY = 32768
PORT_PRIORITY = 128

STATE_BLOCKED = 0
STATE_FORWARDING = 1

SEQ = 0

LINK_COST = 19

HPDU_RESEND_TIME = 10

# globals
root_bridge_id = 0 
root_cost = 0 
bridge_id = 0


def parse_ethernet_header(data):
    # Unpack the header fields from the byte array
    dest_mac = data[0:6]
    src_mac = data[6:12]

    # Extract ethertype. Under 802.1Q, this may be the bytes from the VLAN TAG
    ether_type = (data[12] << 8) + data[13]

    vlan_id = -1
    vlan_tci = -1
    # Check for VLAN tag (0x8200 in network byte order is b'\x82\x00')
    if ether_type == 0x8200:
        vlan_tci = int.from_bytes(data[14:16], byteorder='big')
        vlan_id = vlan_tci & 0x0FFF  # extract the 12-bit VLAN ID
        ether_type = (data[16] << 8) + data[17]

    return dest_mac, src_mac, ether_type, vlan_id, vlan_tci

def create_vlan_tag(ext_id, vlan_id):
    # Use EtherType = 8200h for our custom 802.1Q-like protocol.
    # PCP and DEI bits are used to extend the original VID.
    #
    # The ext_id should be the sum of all nibbles in the MAC address of the
    # host attached to the _access_ port. Ignore the overflow in the 4-bit
    # accumulator.
    #
    # NOTE: Include these 4 extensions bits only in the check for unicast
    #       frames. For multicasts, assume that you're dealing with 802.1Q.
    return struct.pack('!H', 0x8200) + struct.pack('!H', ((ext_id & 0xF) << 12) | (vlan_id & 0x0FFF))

def build_hpdu_header():
    dest = bytes.fromhex("ff ff ff ff ff ff")
    src = get_switch_mac()
    type = 0x0800
    type = type.to_bytes(2, 'big')
    data = bytes([255])
    return dest + src + type + data

def function_on_different_thread(num_interfaces):

    global root_bridge_id, root_cost, bridge_id, SEQ

    initial_time = time.time()
    last_hpdu = time.time()
    last_ppdu_send = time.time()
    

    frame = build_hpdu_header()
    l = len(frame)
    while True:
        # functia asta trebuie sa trimita hpdu si ppdu

        if time.time() < initial_time + STP_TIME_WINDOW \
            or time.time() > last_ppdu_send + STP_TIME_FOR_RESENDING:
            print('sending ppdu')
            # if i am in the first seconds or every STP_TIME_FOR_RESENDING seconds

            # ppdu time
            
            # sending on all interfaces
            for i in range(num_interfaces):
                llc_header = build_llc_hdr()
                ppdu_header = build_ppdu_hdr(SEQ)
                SEQ = (SEQ + 1) % 100
                p = (PORT_PRIORITY >> 4)
                p &= 0x0F
                i &= 0x0FFF
                port_id = (p << 12) | i
                ppdu_config = build_ppdu_config(0, root_bridge_id, root_cost, bridge_id, port_id, 0, 20, 2, 15)
                ppdu = build_ppdu('01:80:c2:00:00:00', get_switch_mac(), llc_header, ppdu_header, ppdu_config)
                send_to_link(i, len(ppdu), ppdu)
            last_ppdu_send = time.time()
        
        if last_hpdu + HPDU_RESEND_TIME < time.time():
            print('sending hpdu')

            for i in range(num_interfaces):
                send_to_link(i, l, frame)
            last_hpdu = time.time()
        time.sleep(0.1)

def is_unicast(mac):
    # instead of converting it to binary, i only have to check if the last bit of the 
    # first byte is 1, aka the second character of the first byte is one of {1, 3, 5, 7, 9, b, d, f}
    odd_bytes = ['1', '3', '5', '7', '9', 'b', 'd', 'f']
    if mac != "ff:ff:ff:ff:ff:ff" and not mac[1] in odd_bytes:
        return True
    return False

def is_trunk(interface_name):
    if interface_name[0:2] == "rr":
        return True
    else:
        return False

def calculate_vid_extension(mac):
    chars = mac.replace(':', "")
    sum = 0
    for char in chars:
        sum += int(char, 16) # base 16
    return sum & 0xf

def add_dot1q(old_data, vid, src_mac):
    new_data = bytearray()
    TCI = ((calculate_vid_extension(src_mac) & 0xF) << 12) | (vid & 0xFFF)

    return bytes(new_data + old_data[0:12] + TPID.to_bytes(2, 'big') + TCI.to_bytes(2, 'big') + old_data[12:])

def remove_dot1q(old_data, src_mac):
    new_data = old_data[0:12] + old_data[16:]
    control_extension = calculate_vid_extension(src_mac)
    frame_extension = (int.from_bytes(old_data[14:16], 'big') >> 12) & 0xF
    return control_extension == frame_extension, bytes(new_data)
    # also check wether the extension is right

def check_extension(src_mac, dest_mac):
    control_extension_src = calculate_vid_extension(src_mac)
    control_extension_dest = calculate_vid_extension(dest_mac)

    return control_extension_src == control_extension_dest

def prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, check_extension):
    if not is_recv_interface_trunk and not is_send_interface_trunk:
        # access -> access: frame stays the same
        print('a -> a , l-am lasat la fel')
        return frame, len(frame)
    elif not is_recv_interface_trunk and is_send_interface_trunk:
        # i have to add the .1q tag
        frame = add_dot1q(frame, vlan_id, src_mac)
        print('a -> t, am pus')
        return frame, len(frame)

    elif is_recv_interface_trunk and not is_send_interface_trunk:
        # i have to remove the .1q tag
        # i also have to check the control sum
        is_extension_right, new_frame = remove_dot1q(frame, dest_mac)
        print('t -> a, am scos')

        if check_extension and not is_extension_right:
            return None, 0
        
        return new_frame, len(new_frame)

    else:
        # recv from trunk, sent to trunk
        print('t -> t, am lasat la fel')
        return frame, len(frame)

def find_valid_interfaces(switch_id, vlan_id):
        interfaces = []
        file = f"./configs/switch{switch_id}.cfg"
        with open(file) as f:
            lines = []
            for line in f.readlines():
                line = line.strip()
                if line:
                    lines.append(line)
            # am toate liniile
            # trebuie sa iterez prin ele si sa le caut pe cele care au vlan-ul = vlan_id sau care sunt TRUNK
            for line in lines[1:]:
                words = line.split()
                if words[0].startswith('rr'):
                    # trunk
                    interfaces.append((words[0], 't'))
                else:
                    if int(words[1]) == vlan_id:
                        interfaces.append((words[0], 'a'))
        return interfaces

def build_ppdu(dst_mac, src_mac, llc_header, ppdu_hdr, ppdu_config):

    # transforming in hex
    dst_mac = dst_mac.replace(':', '')

    # transforming in bytes
    dst_mac = bytes.fromhex(dst_mac)

    llc_length = len(ppdu_hdr) + len(ppdu_config) + len(llc_header)
    llc_length = llc_length.to_bytes(2, 'big')

    return dst_mac + src_mac + llc_length + llc_header + ppdu_hdr + ppdu_config

def build_llc_hdr():
    return bytes([0x42, 0x42, 0x03])

def build_ppdu_hdr(seq):
    seq = seq.to_bytes(4, 'big')
    return bytes([0x00, 0x02, 0x0, 0x80]) + seq

def build_ppdu_config(flags, root_bridge_id, root_path_cost, bridge_id, port_id, message_age, max_age, hello_time, fw_delay):
    flags = flags.to_bytes(1, 'big')
    root_bridge_id = root_bridge_id.to_bytes(8, 'big')
    root_path_cost = root_path_cost.to_bytes(4, 'big')
    bridge_id = bridge_id.to_bytes(8, 'big')
    port_id = port_id.to_bytes(2, 'big')
    message_age = message_age.to_bytes(2, 'big')
    max_age = max_age.to_bytes(2, 'big')
    hello_time = hello_time.to_bytes(2, 'big')
    fw_delay = fw_delay.to_bytes(2, 'big')


    return flags + root_bridge_id + root_path_cost + bridge_id + port_id + message_age + max_age + hello_time + fw_delay



# TASK 1 + 2
def forward(dest_mac, src_mac, interface, length, frame, vlan_id, num_interfaces, switch_id, interfaces_states):
    if interfaces_states[interface] == STATE_FORWARDING:
        MAC_Table[src_mac] = [interface, vlan_id]

    # i have to check the type of interfaces 
    
    is_recv_interface_trunk = is_trunk(get_interface_name(interface))
    print('interfata era trunk?', is_recv_interface_trunk)
    # check if it is unicast
    if is_unicast(dest_mac):
        print('adresa unicast')
        if dest_mac in MAC_Table:
            # sending to known unicast
            print('stiu adresa unicast')
            port_dest, vlan_dest = MAC_Table[dest_mac]
            print('trimit pe vlan', vlan_dest)
            if vlan_dest != vlan_id:
                print("VLAN diferit -> blocat")
                return

            # Dacă VLAN-ul e același, dar extensia diferă (pentru unicast)
            if is_unicast(dest_mac) and calculate_vid_extension(src_mac) != calculate_vid_extension(dest_mac):
                print("Extensie VLAN diferită -> blocat")
                return
            is_send_interface_trunk = is_trunk(get_interface_name(MAC_Table[dest_mac][0]))
            print('interfata dest e trunk?', is_send_interface_trunk)

            # i have to check if src and dst are in the same vlan


            frame, length = prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, True)
            print('done preparing')
            if frame == None:
                # the frame didn't pass the extension test
                return
            if interfaces_states[MAC_Table[dest_mac][0]] == STATE_FORWARDING:
                send_to_link(MAC_Table[dest_mac][0], length, frame)
                print('sent')
        else:
            # unknown unicast
            print('unknown unicast, looking in config')
            interfaces = find_valid_interfaces(switch_id, vlan_id)

            # sending on all valid interfaces
            for o in range(num_interfaces):
                if o == interface:
                    continue # not sending on the recv int
                if interfaces_states[o] == STATE_BLOCKED:
                    continue

                # cachecking if the interface is valid
                ok = False
                for i in range(len(interfaces)):
                    if get_interface_name(o) == interfaces[i][0]:
                        ok = True
                        if interfaces[i][1] == 't':
                            is_send_interface_trunk = True
                        else:
                            is_send_interface_trunk = False
                if ok:
                    # interfata is valid
                    new_frame, new_length = prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, False)
                    if new_frame is not None and interfaces_states[o] == STATE_FORWARDING:
                        send_to_link(o, new_length, new_frame)


    else:  # broadcast or multicast
        print('nu e unicast, broadcast/multicast')
        print('vlan id', vlan_id)

        interfaces = find_valid_interfaces(switch_id, vlan_id)

        # trimitem frame-ul pe toate interfetele valide
        for o in range(num_interfaces):
            if o == interface:
                continue  # nu trimitem pe portul de recepție

            # caut sa vad daca interfata asta e valida
            ok = False
            for i in range(len(interfaces)):
                if get_interface_name(o) == interfaces[i][0]:
                    ok = True
                    if interfaces[i][1] == 't':
                        is_send_interface_trunk = True
                    else:
                        is_send_interface_trunk = False
            if ok:
                # interfata e valida
                new_frame, new_length = prepare_frame(frame, length, is_recv_interface_trunk, is_send_interface_trunk, vlan_id, src_mac, dest_mac, False)
                if new_frame is not None and interfaces_states[o] == STATE_FORWARDING:
                    send_to_link(o, new_length, new_frame)
                    print(f'Sent broadcast to port {o}')


def main():

    # first, i check the time
    initial_time = time.time()
    
    global SEQ
   


    # init returns the max interface number. Our interfaces
    # are 0, 1, 2, ..., init_ret value + 1
    switch_id = sys.argv[1]

    num_interfaces = wrapper.init(sys.argv[2:])
    
    interfaces = range(0, num_interfaces)

    interfaces_state = [STATE_FORWARDING] * num_interfaces

    print("# Starting switch with id {}".format(switch_id), flush=True)
    print("[INFO] Switch MAC", ':'.join(f'{b:02x}' for b in get_switch_mac()))

    # bridge and root bridge id
    global bridge_id, root_bridge_id, root_port, root_cost
    bridge_id = BRIDGE_PRIORIY.to_bytes(2, 'big') + get_switch_mac()
    bridge_id = int.from_bytes(bridge_id, 'big')
    root_bridge_id = bridge_id
    root_port = -1 # i am root for now
    designated_port = -1
    root_cost = 0

    



    # Example of running a function on a separate thread.
    t = threading.Thread(target=function_on_different_thread, args=(num_interfaces,))
    t.start()

    # Printing interface names
    for i in interfaces:
        print(get_interface_name(i))

    while True:
        # Note that data is of type bytes([...]).
        # b1 = bytes([72, 101, 108, 108, 111])  # "Hello"
        # b2 = bytes([32, 87, 111, 114, 108, 100])  # " World"
        # b3 = b1[0:2] + b[3:4].
        interface, data, length = recv_from_any_link()

        if data[0:6] == b'\xff\xff\xff\xff\xff\xff' and data[12:14] == b'\x08\x00' and data[14:] == b'\xff':
            print('recevived hpdu')
            # this is a hpdu packet, i ignore it
            continue

        elif data[14:17] == bytes([0x42, 0x42, 0x03]): # ppdu packet
            print('recevived ppdu')

            # it has the llc header -> it's ppdu

            llc_header = data[14:17]
            ppdu_hdr = data[17:25]
            ppdu_config = data[25:56]

            # does it have a higher priority root bridge id?
            frame_root_bridge_id = int.from_bytes(ppdu_config[1:9], 'big')
            cost = int.from_bytes(ppdu_config[9:13], 'big')
            frame_bridge_id = int.from_bytes(ppdu_config[13:21], 'big')

            print('received root_id', frame_bridge_id)
            # time.sleep(5)
            

            if frame_root_bridge_id < root_bridge_id:
                root_bridge_id = frame_root_bridge_id
                root_cost = cost + LINK_COST
                root_port = interface
            elif frame_root_bridge_id == root_bridge_id:
        
                # we need a tiebreaker, cost
                frame_cost = int.from_bytes(ppdu_config[9:13], 'big')
                if frame_cost + LINK_COST < root_cost:
                    root_cost = frame_cost + LINK_COST
                    root_port = interface
                elif frame_cost + LINK_COST == root_cost:
                    # tiebreaker by bridge id
                    frame_bridge_id = int.from_bytes(ppdu_config[13:21], 'big')
                    current_bridge_id = bridge_id
                    if frame_bridge_id < current_bridge_id:
                        root_port = interface

            # updating the tree
            if bridge_id == root_bridge_id:
                # i am still root
                for i in interfaces:
                    interfaces_state[i] = STATE_FORWARDING
                print('i am root')
            else:
                for i in interfaces:
                    if i == root_port:
                        interfaces_state[i] = STATE_FORWARDING
                    else:
                        if get_interface_name(i).startswith('rr'):
                            # i ony block the interfaces to other switches
                            interfaces_state[i] = STATE_BLOCKED
            print('interfaces states')
            for i in interfaces:
                print('interface', get_interface_name(i), 'is ', interfaces_state[i])
                        
            continue
            
        
        else: # regular frame => i can parse it and check the vlan

            dest_mac, src_mac, ethertype, vlan_id, vlan_tci = parse_ethernet_header(data)

            # Print the MAC src and MAC dst in human readable format
            dest_mac = ':'.join(f'{b:02x}' for b in dest_mac)
            src_mac = ':'.join(f'{b:02x}' for b in src_mac)

            # Note. Adding a VLAN tag can be as easy as
            # tagged_frame = data[0:12] + create_vlan_tag(5, 10) + data[12:]

            print(f'Destination MAC: {dest_mac}')
            print(f'Source MAC: {src_mac}')
            print(f'EtherType: {ethertype}')

            print("Received frame of size {} on interface {}".format(length, interface), flush=True)

            if vlan_id == -1:
                    file = "./configs/switch" + str(switch_id) + ".cfg"
                    with open(file) as f:
                        lines = []
                        for line in f.readlines():
                            line = line.strip()
                            if line:
                                lines.append(line)
                        name = get_interface_name(interface)
                        for line in lines[1:]: # ignore the forst line
                            words = line.split(' ')
                            if name == words[0]:
                                if not name.startswith('rr'):
                                    vlan_id = int(words[1])
                
            print('am primit din vlan', vlan_id)
            forward(dest_mac, src_mac, interface, length, data, vlan_id, num_interfaces, switch_id, interfaces_state)

        

        # first thing, i have to check if the frame is STP type

        


        # data is of type bytes.
        # send_to_link(i, length, data)

if __name__ == "__main__":
    main()
