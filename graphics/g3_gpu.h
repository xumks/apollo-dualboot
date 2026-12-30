/* SPDX-License-Identifier: MIT. Single-use worker. Process exit releases Vulkan
 * objects after DRM restoration, also on a fence timeout (no unbounded idle). */
#include <vulkan/vulkan.h>
#include "g3_spv.h"
#define CHECK(op) do { vk_error=(op); if (vk_error!=VK_SUCCESS) { vk_line=__LINE__; return 0; } } while(0)
#ifdef APOLLO_G4
enum { FRAME_BYTES=4352*2400, BUFFER_BYTES=FRAME_BYTES+2*640*800*4 };
#ifndef G3_HOST_TEST
extern unsigned keys,motions,clicks,cx,cy,marker_x,marker_y,commits;
extern int g4_init(uint32_t*,int),g4_events(unsigned);
extern int g4_init_error,g4_init_errno,g4_connect_error;
#else
static unsigned cx=100,cy=500,marker_x=200,marker_y=200,clicks;
#endif
#else
enum { FRAME_BYTES=4352*2400, BUFFER_BYTES=FRAME_BYTES };
#endif
static VkDevice device;
static VkQueue queue;
static VkFence fence;
static VkCommandBuffer command;
static VkCommandPool pool;
static VkPipeline pipeline;
static VkPipelineLayout layout;
static VkDescriptorSet set;
static VkBuffer buffer;
static VkResult vk_error;
static int vk_line;
static int gpu_init_error;
static VkPhysicalDeviceProperties props;
static void *pixels;
static unsigned rendered;
/* gpu_init_error: 0 success; 1..24 distinct initialization branches. */
static int gpu_init(void){
    VkInstance instance;
    VkPhysicalDevice physical=VK_NULL_HANDLE;
    VkApplicationInfo app={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.pApplicationName="Apollo RAM GPU probe",.apiVersion=VK_API_VERSION_1_0};
    VkInstanceCreateInfo create={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&app};
    gpu_init_error=1;
    CHECK(vkCreateInstance(&create,NULL,&instance));
    gpu_init_error=2;
    uint32_t count=0;CHECK(vkEnumeratePhysicalDevices(instance,&count,NULL));
    if (!count || count>8) return 0;
    gpu_init_error=3;
    VkPhysicalDevice devices[8];CHECK(vkEnumeratePhysicalDevices(instance,&count,devices));
    for (uint32_t i=0;i<count;++i) {
        vkGetPhysicalDeviceProperties(devices[i],&props);
        if (props.vendorID==0x5143 && props.deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU && !strcmp(props.deviceName,"Turnip Adreno (TM) 650")) {
            physical=devices[i];break;
        }
    }
#ifdef G3_HOST_TEST
    if (!physical && count==1 && props.deviceType==VK_PHYSICAL_DEVICE_TYPE_CPU) physical=devices[0];
#endif
    if (!physical) { gpu_init_error=4;return 0; }
    uint32_t families=0;vkGetPhysicalDeviceQueueFamilyProperties(physical,&families,NULL);
    if (!families || families>32) { gpu_init_error=5;return 0; }
    VkQueueFamilyProperties family[32];vkGetPhysicalDeviceQueueFamilyProperties(physical,&families,family);
    uint32_t queue_index=UINT32_MAX;
    for (uint32_t i=0;i<families;++i) if (family[i].queueCount && (family[i].queueFlags&VK_QUEUE_COMPUTE_BIT)) { queue_index=i;break; }
    if (queue_index==UINT32_MAX) { gpu_init_error=6;return 0; }
    float priority=1;
    VkDeviceQueueCreateInfo queue_create={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=queue_index,.queueCount=1,.pQueuePriorities=&priority};
    VkDeviceCreateInfo device_create={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&queue_create};
    gpu_init_error=7;
    CHECK(vkCreateDevice(physical,&device_create,NULL,&device));
    vkGetDeviceQueue(device,queue_index,0,&queue);

    if (props.limits.maxStorageBufferRange<BUFFER_BYTES) { gpu_init_error=8;return 0; }
    VkBufferCreateInfo b={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=BUFFER_BYTES,
        .usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
    gpu_init_error=9;
    CHECK(vkCreateBuffer(device,&b,NULL,&buffer));
    VkMemoryRequirements req;vkGetBufferMemoryRequirements(device,buffer,&req);
    if(req.size>16*1024*1024) { gpu_init_error=10;return 0; }
    VkPhysicalDeviceMemoryProperties mem;vkGetPhysicalDeviceMemoryProperties(physical,&mem);
    uint32_t index=UINT32_MAX;
    for(uint32_t i=0;i<mem.memoryTypeCount;i++){
        unsigned flags=mem.memoryTypes[i].propertyFlags;
        unsigned need=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        if((req.memoryTypeBits&(1u<<i)) && (flags&need)==need){
            index=i;if(flags&VK_MEMORY_PROPERTY_HOST_CACHED_BIT) break;
        }
    }
    if(index==UINT32_MAX) { gpu_init_error=11;return 0; }
    VkDeviceMemory memory;
    VkMemoryAllocateInfo alloc={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=req.size,.memoryTypeIndex=index};
    gpu_init_error=12;
    CHECK(vkAllocateMemory(device,&alloc,NULL,&memory));
    gpu_init_error=13;
    CHECK(vkBindBufferMemory(device,buffer,memory,0));
    gpu_init_error=14;
    CHECK(vkMapMemory(device,memory,0,VK_WHOLE_SIZE,0,&pixels));
    VkDescriptorSetLayoutBinding binding={0,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,NULL};
    VkDescriptorSetLayoutCreateInfo dc={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=1,.pBindings=&binding};
    VkDescriptorSetLayout dl;
    gpu_init_error=15;
    CHECK(vkCreateDescriptorSetLayout(device,&dc,NULL,&dl));
#ifdef APOLLO_G4
    VkPushConstantRange push={VK_SHADER_STAGE_COMPUTE_BIT,0,24};
#ifndef G3_HOST_TEST
    gpu_init_error=16;
    if(!g4_init((uint32_t*)pixels+FRAME_BYTES/4,0))return 0;
#else
    FILE *file=fopen("surfaces.bin","rb");
    if(!file || fread((char*)pixels+FRAME_BYTES,1,BUFFER_BYTES-FRAME_BYTES,file)!=BUFFER_BYTES-FRAME_BYTES || fclose(file)){ gpu_init_error=16;return 0; }
#endif
#else
    VkPushConstantRange push={VK_SHADER_STAGE_COMPUTE_BIT,0,4};
#endif
    VkPipelineLayoutCreateInfo lc={.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,.setLayoutCount=1,
        .pSetLayouts=&dl,.pushConstantRangeCount=1,.pPushConstantRanges=&push};
    gpu_init_error=17;
    CHECK(vkCreatePipelineLayout(device,&lc,NULL,&layout));
    VkShaderModuleCreateInfo sc={.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,.codeSize=sizeof(g3_spv),.pCode=g3_spv};
    VkShaderModule module;
    gpu_init_error=18;
    CHECK(vkCreateShaderModule(device,&sc,NULL,&module));
    VkComputePipelineCreateInfo pc={.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,.layout=layout,
        .stage={.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_COMPUTE_BIT,.module=module,.pName="main"}};
    gpu_init_error=19;
    CHECK(vkCreateComputePipelines(device,VK_NULL_HANDLE,1,&pc,NULL,&pipeline));
    VkDescriptorPoolSize size={VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1};
    VkDescriptorPoolCreateInfo dp={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,.maxSets=1,.poolSizeCount=1,.pPoolSizes=&size};
    VkDescriptorPool descriptors;
    gpu_init_error=20;
    CHECK(vkCreateDescriptorPool(device,&dp,NULL,&descriptors));
    VkDescriptorSetAllocateInfo da={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,.descriptorPool=descriptors,
        .descriptorSetCount=1,.pSetLayouts=&dl};
    gpu_init_error=21;
    CHECK(vkAllocateDescriptorSets(device,&da,&set));
    VkDescriptorBufferInfo info={buffer,0,BUFFER_BYTES};
    VkWriteDescriptorSet write={.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=set,.descriptorCount=1,
        .descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.pBufferInfo=&info};
    vkUpdateDescriptorSets(device,1,&write,0,NULL);
    VkCommandPoolCreateInfo cp={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.queueFamilyIndex=queue_index};
    gpu_init_error=22;
    CHECK(vkCreateCommandPool(device,&cp,NULL,&pool));
    VkCommandBufferAllocateInfo ca={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=pool,
        .level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    gpu_init_error=23;
    CHECK(vkAllocateCommandBuffers(device,&ca,&command));
    VkFenceCreateInfo fc={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    gpu_init_error=24;
    CHECK(vkCreateFence(device,&fc,NULL,&fence));
    gpu_init_error=0;
    return 1;
}
static int gpu_frame(unsigned f,void *dst){
    CHECK(vkResetCommandPool(device,pool,0));
    CHECK(vkResetFences(device,1,&fence));
    VkCommandBufferBeginInfo begin={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    CHECK(vkBeginCommandBuffer(command,&begin));
    vkCmdBindPipeline(command,VK_PIPELINE_BIND_POINT_COMPUTE,pipeline);
    vkCmdBindDescriptorSets(command,VK_PIPELINE_BIND_POINT_COMPUTE,layout,0,1,&set,0,NULL);
#ifdef APOLLO_G4
#ifndef G3_HOST_TEST
    if(!g4_events(f))return 0;
#else
    clicks=f/60;
#endif
    uint32_t args[]={f,cx,cy,marker_x,marker_y,clicks};
    vkCmdPushConstants(command,layout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof args,args);
#else
    vkCmdPushConstants(command,layout,VK_SHADER_STAGE_COMPUTE_BIT,0,4,&f);
#endif
    vkCmdDispatch(command,135,300,1);
    VkMemoryBarrier barrier={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,.srcAccessMask=VK_ACCESS_SHADER_WRITE_BIT,.dstAccessMask=VK_ACCESS_HOST_READ_BIT};
    vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,1,&barrier,0,NULL,0,NULL);
    CHECK(vkEndCommandBuffer(command));
    VkSubmitInfo submit={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&command};
    CHECK(vkQueueSubmit(queue,1,&submit,fence));
    CHECK(vkWaitForFences(device,1,&fence,VK_TRUE,500000000));
    const uint32_t *p=pixels;
#ifdef APOLLO_G4
    if(p[0]!=0x120000+f || p[520*1088+250]!=0x31e5cd ||
       p[1100*1088+500]!=0x682acf || p[1020*1088+550]!=0xa883ff ||
       p[2399*1088]!=0x18e8ff || p[2399*1088+1079]!=(f==239?0x18e8ff:0x112244) ||
       p[1900*1088+540]!=(clicks%2?0xff9844:0x18e8ff)) return 0;
#else
    unsigned x=200+abs((int)f*17%1360-680),y=240+abs((int)f*32%3840-1920);
    unsigned accent=f/60%2 ? 0xff9844:0x18e8ff;
    if(p[0]!=0x120000+f || p[y*1088+x]!=0xffffff || p[y*1088+x+110]!=accent ||
       p[2399*1088]!=accent || p[2399*1088+1079]!=(f==239?accent:0x112244)) return 0;
#endif
    for(unsigned row=0;row<2400;row++)
        memcpy((char *)dst+row*4352,p+row*1088,4320);
    ++rendered;
    return 1;
}
#undef CHECK
